#!/usr/bin/env python3
"""Token用量分析工具 - 从MiniMax API账单CSV生成HTML分析报告"""

import argparse
import json
import sys
from pathlib import Path

import pandas as pd


def load_csv(files: list[str]) -> pd.DataFrame:
    """加载并合并多个CSV文件"""
    dfs = []
    for f in files:
        df = pd.read_csv(f, dtype={'消费金额': str, '代金券后消费金额': str})
        dfs.append(df)
    df = pd.concat(dfs, ignore_index=True)

    # 解析时间: "2026-05-22 23:00-24:00" -> 取开始时间
    df['时间'] = pd.to_datetime(df['消费时间'].str.extract(r'(\d{4}-\d{2}-\d{2} \d{2})')[0], format='%Y-%m-%d %H')
    df['日期'] = df['时间'].dt.date
    df['小时'] = df['时间'].dt.hour

    # 数值列
    for col in ['输入消费数', '输出消费数', '总消费数']:
        df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0).astype(int)

    # 简化接口名称
    df['接口类型'] = df['消费接口'].str.replace(r'\(.*\)', '', regex=True).str.strip()

    return df


def format_tokens(n: int) -> str:
    """格式化token数量"""
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def gen_chart_data(df: pd.DataFrame) -> dict:
    """生成图表数据"""
    # 每日数据 - 包含调用次数
    daily = df.groupby('日期').agg(
        input_tokens=('输入消费数', 'sum'),
        output_tokens=('输出消费数', 'sum'),
        total_tokens=('总消费数', 'sum'),
        calls=('总消费数', 'count')
    ).sort_index().reset_index()
    daily['date'] = daily['日期'].astype(str)

    # 小时热力图数据 - 使用调用次数
    hourly_pivot = df.pivot_table(index='日期', columns='小时', values='总消费数', aggfunc='count', fill_value=0)
    hourly_data = []
    for date in sorted(hourly_pivot.index):
        row = {'date': str(date)}
        for h in range(24):
            row[f'h{h}'] = int(hourly_pivot.loc[date, h]) if h in hourly_pivot.columns else 0
        hourly_data.append(row)

    # 接口分布 - Token
    endpoint = df.groupby('接口类型')['总消费数'].sum().sort_values(ascending=False)
    endpoint_data = [{'label': k, 'value': int(v)} for k, v in endpoint.items()]

    # 接口调用次数分布
    endpoint_calls = df.groupby('接口类型')['总消费数'].count().sort_values(ascending=False)
    endpoint_calls_data = [{'label': k, 'value': int(v)} for k, v in endpoint_calls.items()]

    # 总调用次数
    total_calls = int(df['总消费数'].count())

    # Cache分析
    cache_read = int(df[df['接口类型'] == 'cache-read']['总消费数'].sum())
    cache_create = int(df[df['接口类型'] == 'cache-create']['总消费数'].sum())
    chat = int(df[df['接口类型'] == 'chatcompletion-v2']['总消费数'].sum())
    cache_read_calls = int(df[df['接口类型'] == 'cache-read']['总消费数'].count())
    cache_create_calls = int(df[df['接口类型'] == 'cache-create']['总消费数'].count())
    chat_calls = int(df[df['接口类型'] == 'chatcompletion-v2']['总消费数'].count())
    total_cache = cache_read + cache_create
    hit_rate = cache_read / total_cache * 100 if total_cache > 0 else 0

    # Cache每日趋势
    cache_daily = df[df['接口类型'].isin(['cache-read', 'cache-create'])].pivot_table(
        index='日期', columns='接口类型', values='总消费数', aggfunc='sum', fill_value=0
    ).reset_index()
    cache_daily['date'] = cache_daily['日期'].astype(str)
    cache_daily['hit_rate'] = cache_daily.apply(
        lambda r: r['cache-read'] / (r['cache-read'] + r['cache-create']) * 100
        if (r.get('cache-read', 0) + r.get('cache-create', 0)) > 0 else 0, axis=1
    )

    # 模型分布 - Token
    model = df.groupby('消费模型')['总消费数'].sum().sort_values(ascending=False)
    model_data = [{'label': k, 'value': int(v)} for k, v in model.items()]

    # 模型调用次数分布
    model_calls = df.groupby('消费模型')['总消费数'].count().sort_values(ascending=False)
    model_calls_data = [{'label': k, 'value': int(v)} for k, v in model_calls.items()]

    # 异常检测
    daily_total = df.groupby('日期')['总消费数'].sum()
    mean = daily_total.mean()
    std = daily_total.std()
    threshold = mean + 2 * std
    anomalies = daily_total[daily_total > threshold]

    return {
        'daily': daily[['date', 'input_tokens', 'output_tokens', 'total_tokens', 'calls']].to_dict('records'),
        'hourly': hourly_data,
        'endpoint': endpoint_data,
        'endpoint_calls': endpoint_calls_data,
        'total_calls': total_calls,
        'cache': {
            'read': cache_read,
            'create': cache_create,
            'chat': chat,
            'hit_rate': round(hit_rate, 1),
            'read_calls': cache_read_calls,
            'create_calls': cache_create_calls,
            'chat_calls': chat_calls
        },
        'cache_daily': cache_daily[['date', 'hit_rate']].to_dict('records') if not cache_daily.empty else [],
        'model': model_data,
        'model_calls': model_calls_data,
        'anomalies': [{'date': str(d), 'value': int(v), 'pct': round((v - mean) / mean * 100, 1)}
                      for d, v in anomalies.items()]
    }


def generate_html(df: pd.DataFrame, chart_data: dict, title: str = 'Token用量分析报告') -> str:
    """生成完整HTML报告"""

    # 计算概览数据
    total = df['总消费数'].sum()
    input_t = df['输入消费数'].sum()
    output_t = df['输出消费数'].sum()
    days = df['日期'].nunique()
    daily_avg = total / days if days > 0 else 0

    daily = df.groupby('日期')['总消费数'].sum()
    peak_date = daily.idxmax()
    peak_val = daily.max()

    model_share = df.groupby('消费模型')['总消费数'].sum().sort_values(ascending=False)
    main_model = model_share.index[0]

    # JSON数据
    chart_json = json.dumps(chart_data, ensure_ascii=False)

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Microsoft YaHei', sans-serif; background: #f5f7fa; color: #1e293b; line-height: 1.6; }}
    .container {{ max-width: 1200px; margin: 0 auto; padding: 24px; }}
    h1 {{ text-align: center; margin: 24px 0 8px; font-size: 28px; color: #0f172a; }}
    .subtitle {{ text-align: center; color: #64748b; margin-bottom: 32px; }}
    .section {{ background: white; border-radius: 12px; padding: 24px; margin-bottom: 24px; box-shadow: 0 1px 3px rgba(0,0,0,0.08); }}
    .section h2 {{ font-size: 18px; color: #334155; margin-bottom: 16px; padding-bottom: 8px; border-bottom: 2px solid #e2e8f0; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 16px; margin-bottom: 24px; }}
    .card {{ background: linear-gradient(135deg, #3b82f6, #2563eb); color: white; border-radius: 10px; padding: 20px; text-align: center; }}
    .card:nth-child(2) {{ background: linear-gradient(135deg, #10b981, #059669); }}
    .card:nth-child(3) {{ background: linear-gradient(135deg, #f59e0b, #d97706); }}
    .card:nth-child(4) {{ background: linear-gradient(135deg, #8b5cf6, #7c3aed); }}
    .card:nth-child(5) {{ background: linear-gradient(135deg, #ef4444, #dc2626); }}
    .card:nth-child(6) {{ background: linear-gradient(135deg, #06b6d4, #0891b2); }}
    .card-value {{ font-size: 22px; font-weight: 700; }}
    .card-label {{ font-size: 12px; opacity: 0.9; margin-top: 4px; }}
    .chart-container {{ position: relative; height: 300px; margin-bottom: 16px; }}
    .chart-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 24px; }}
    .stats-row {{ display: flex; gap: 24px; flex-wrap: wrap; margin-bottom: 20px; }}
    .stat-item {{ text-align: center; }}
    .stat-value {{ display: block; font-size: 20px; font-weight: 700; color: #1e40af; }}
    .stat-label {{ font-size: 12px; color: #64748b; }}
    .data-table {{ width: 100%; border-collapse: collapse; margin-top: 12px; }}
    .data-table th, .data-table td {{ padding: 10px 14px; text-align: left; border-bottom: 1px solid #e2e8f0; }}
    .data-table th {{ background: #f8fafc; font-weight: 600; color: #475569; }}
    .data-table tr:hover {{ background: #f8fafc; }}
    .anomaly {{ color: #ef4444; font-weight: 700; }}
    .no-data {{ color: #94a3b8; font-style: italic; padding: 20px; text-align: center; }}
    .note {{ color: #64748b; font-size: 13px; margin-top: 8px; }}
    .heatmap-grid {{ display: grid; gap: 2px; font-size: 10px; }}
    .heatmap-row {{ display: flex; gap: 2px; }}
    .heatmap-label {{ width: 80px; font-size: 11px; color: #64748b; line-height: 24px; }}
    .heatmap-cells {{ display: flex; gap: 2px; }}
    .heatmap-cell {{ width: 24px; height: 24px; border-radius: 3px; background: #f0f9ff; text-align: center; line-height: 24px; font-size: 9px; color: #64748b; }}
    .heatmap-cell.high {{ background: #3b82f6; color: white; }}
    .heatmap-cell.medium {{ background: #93c5fd; }}
    @media (max-width: 768px) {{ .chart-row {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>
<div class="container">
    <h1>{title}</h1>
    <p class="subtitle">数据来源: MiniMax API 账单</p>

    <div class="section">
        <h2>概览</h2>
        <div class="cards">
            <div class="card">
                <div class="card-value">{format_tokens(total)}</div>
                <div class="card-label">总Token消耗</div>
            </div>
            <div class="card">
                <div class="card-value">{format_tokens(int(daily_avg))}</div>
                <div class="card-label">日均消耗</div>
            </div>
            <div class="card">
                <div class="card-value">{peak_date}</div>
                <div class="card-label">峰值日期 ({format_tokens(peak_val)})</div>
            </div>
            <div class="card">
                <div class="card-value">{input_t / total * 100:.1f}% / {output_t / total * 100:.1f}%</div>
                <div class="card-label">输入 / 输出 比例</div>
            </div>
            <div class="card">
                <div class="card-value">{days}天</div>
                <div class="card-label">数据跨度</div>
            </div>
            <div class="card">
                <div class="card-value">{main_model}</div>
                <div class="card-label">主要模型 ({format_tokens(model_share.iloc[0])})</div>
            </div>
            <div class="card">
                <div class="card-value">{format_tokens(chart_data['total_calls'])}</div>
                <div class="card-label">总调用次数</div>
            </div>
        </div>
    </div>

    <div class="section">
        <h2>每日Token消耗趋势</h2>
        <div class="chart-container">
            <canvas id="dailyChart"></canvas>
        </div>
    </div>

    <div class="section">
        <h2>每日调用次数趋势</h2>
        <div class="chart-container">
            <canvas id="callsChart"></canvas>
        </div>
    </div>

    <div class="section">
        <h2>小时级消耗热力图</h2>
        <div id="heatmap" class="heatmap-grid"></div>
    </div>

    <div class="section">
        <h2>接口分析</h2>
        <div class="chart-row">
            <div class="chart-container">
                <canvas id="endpointChart"></canvas>
            </div>
            <div class="chart-container">
                <canvas id="cacheChart"></canvas>
            </div>
        </div>
    </div>

    <div class="section">
        <h2>Cache效率分析</h2>
        <div class="stats-row">
            <div class="stat-item">
                <span class="stat-value">{format_tokens(chart_data['cache']['read'])}</span>
                <span class="stat-label">Cache Read Token ({format_tokens(chart_data['cache']['read_calls'])}次)</span>
            </div>
            <div class="stat-item">
                <span class="stat-value">{format_tokens(chart_data['cache']['create'])}</span>
                <span class="stat-label">Cache Create Token ({format_tokens(chart_data['cache']['create_calls'])}次)</span>
            </div>
            <div class="stat-item">
                <span class="stat-value">{format_tokens(chart_data['cache']['chat'])}</span>
                <span class="stat-label">Chat Completion Token ({format_tokens(chart_data['cache']['chat_calls'])}次)</span>
            </div>
            <div class="stat-item">
                <span class="stat-value">{chart_data['cache']['hit_rate']}%</span>
                <span class="stat-label">Cache命中率</span>
            </div>
        </div>
        <div class="chart-container">
            <canvas id="cacheHitChart"></canvas>
        </div>
    </div>

    <div class="section">
        <h2>接口调用次数分析</h2>
        <div class="chart-container">
            <canvas id="endpointCallsChart"></canvas>
        </div>
    </div>

    <div class="section">
        <h2>模型消耗</h2>
        <div class="chart-row">
            <div class="chart-container">
                <canvas id="modelChart"></canvas>
            </div>
            <div class="chart-container">
                <canvas id="modelCallsChart"></canvas>
            </div>
        </div>
    </div>

    <div class="section">
        <h2>异常检测</h2>
        <div id="anomalyTable"></div>
    </div>
</div>

<script>
const DATA = {chart_json};

// 格式化数字
function formatNum(n) {{
    if (n >= 1e9) return (n/1e9).toFixed(2) + 'B';
    if (n >= 1e6) return (n/1e6).toFixed(1) + 'M';
    if (n >= 1e3) return (n/1e3).toFixed(1) + 'K';
    return n.toString();
}}

// 每日趋势图
new Chart(document.getElementById('dailyChart'), {{
    type: 'line',
    data: {{
        labels: DATA.daily.map(d => d.date),
        datasets: [
            {{label: '输入Token', data: DATA.daily.map(d => d.input_tokens), borderColor: '#3b82f6', backgroundColor: 'rgba(59,130,246,0.1)', fill: true, tension: 0.3}},
            {{label: '输出Token', data: DATA.daily.map(d => d.output_tokens), borderColor: '#f59e0b', backgroundColor: 'rgba(245,158,11,0.1)', fill: true, tension: 0.3}}
        ]
    }},
    options: {{
        responsive: true,
        maintainAspectRatio: false,
        plugins: {{legend: {{position: 'top'}}}},
        scales: {{
            y: {{ticks: {{callback: v => formatNum(v)}}}}
        }}
    }}
}});

// 接口饼图
new Chart(document.getElementById('endpointChart'), {{
    type: 'doughnut',
    data: {{
        labels: DATA.endpoint.map(d => d.label),
        datasets: [{{data: DATA.endpoint.map(d => d.value), backgroundColor: ['#3b82f6','#f59e0b','#10b981','#ef4444','#8b5cf6']}}]
    }},
    options: {{responsive: true, maintainAspectRatio: false}}
}});

// Cache每日柱状图
const cacheEndpoint = DATA.endpoint.find(d => d.label === 'cache-read' || d.label === 'cache-create');
new Chart(document.getElementById('cacheChart'), {{
    type: 'bar',
    data: {{
        labels: DATA.daily.map(d => d.date),
        datasets: [
            {{label: 'cache-read', data: DATA.daily.map(d => 0), backgroundColor: '#3b82f6'}},
            {{label: 'cache-create', data: DATA.daily.map(d => 0), backgroundColor: '#f59e0b'}}
        ]
    }},
    options: {{responsive: true, maintainAspectRatio: false, plugins: {{legend: {{position: 'top'}}}}}}
}});

// Cache命中率趋势
new Chart(document.getElementById('cacheHitChart'), {{
    type: 'line',
    data: {{
        labels: DATA.cache_daily.map(d => d.date),
        datasets: [{{label: 'Cache命中率 %', data: DATA.cache_daily.map(d => d.hit_rate), borderColor: '#10b981', tension: 0.3}}]
    }},
    options: {{
        responsive: true,
        maintainAspectRatio: false,
        scales: {{y: {{min: 0, max: 100}}}},
        plugins: {{legend: {{position: 'top'}}}}
    }}
}});

// 模型柱状图
new Chart(document.getElementById('modelChart'), {{
    type: 'bar',
    data: {{
        labels: DATA.model.map(d => d.label),
        datasets: [{{label: 'Token消耗', data: DATA.model.map(d => d.value), backgroundColor: '#3b82f6'}}]
    }},
    options: {{
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: 'y',
        plugins: {{legend: {{display: false}}}},
        scales: {{x: {{ticks: {{callback: v => formatNum(v)}}}}}}
    }}
}});

// 每日调用次数趋势
new Chart(document.getElementById('callsChart'), {{
    type: 'bar',
    data: {{
        labels: DATA.daily.map(d => d.date),
        datasets: [{{label: '调用次数', data: DATA.daily.map(d => d.calls), backgroundColor: '#8b5cf6'}}]
    }},
    options: {{
        responsive: true,
        maintainAspectRatio: false,
        plugins: {{legend: {{position: 'top'}}}}
    }}
}});

// 接口调用次数饼图
new Chart(document.getElementById('endpointCallsChart'), {{
    type: 'doughnut',
    data: {{
        labels: DATA.endpoint_calls.map(d => d.label),
        datasets: [{{data: DATA.endpoint_calls.map(d => d.value), backgroundColor: ['#3b82f6','#f59e0b','#10b981','#ef4444','#8b5cf6']}}]
    }},
    options: {{responsive: true, maintainAspectRatio: false}}
}});

// 模型调用次数柱状图
new Chart(document.getElementById('modelCallsChart'), {{
    type: 'bar',
    data: {{
        labels: DATA.model_calls.map(d => d.label),
        datasets: [{{label: '调用次数', data: DATA.model_calls.map(d => d.value), backgroundColor: '#10b981'}}]
    }},
    options: {{
        responsive: true,
        maintainAspectRatio: false,
        indexAxis: 'y',
        plugins: {{legend: {{display: false}}}}
    }}
}});

// 热力图
function buildHeatmap() {{
    const container = document.getElementById('heatmap');
    const hours = Array.from({{length: 24}}, (_, i) => i);

    // 计算最大值用于着色
    let maxVal = 0;
    DATA.hourly.forEach(row => {{
        hours.forEach(h => {{ maxVal = Math.max(maxVal, row['h'+h] || 0); }});
    }});

    // 表头
    let html = '<div class="heatmap-row"><div class="heatmap-label"></div><div class="heatmap-cells">';
    hours.forEach(h => {{ html += `<div class="heatmap-cell" style="width:24px;text-align:center;">${{h.toString().padStart(2,'0')}}</div>`; }});
    html += '</div></div>';

    // 数据行
    DATA.hourly.forEach(row => {{
        html += `<div class="heatmap-row"><div class="heatmap-label">${{row.date}}</div><div class="heatmap-cells">`;
        hours.forEach(h => {{
            const val = row['h'+h] || 0;
            const pct = maxVal > 0 ? val / maxVal : 0;
            const cls = pct > 0.7 ? 'high' : pct > 0.3 ? 'medium' : '';
            html += `<div class="heatmap-cell ${{cls}}" title="${{formatNum(val)}}">${{pct > 0.1 ? formatNum(val) : ''}}</div>`;
        }});
        html += '</div></div>';
    }});

    container.innerHTML = html;
}}
buildHeatmap();

// 异常表格
function buildAnomalyTable() {{
    const container = document.getElementById('anomalyTable');
    if (!DATA.anomalies.length) {{
        container.innerHTML = '<p class="no-data">未检测到异常消耗时段</p>';
        return;
    }}
    let html = '<table class="data-table"><thead><tr><th>日期</th><th>消耗量</th><th>日均值</th><th>偏差</th></tr></thead><tbody>';
    const meanVal = DATA.daily.reduce((s, d) => s + d.total_tokens, 0) / DATA.daily.length;
    DATA.anomalies.forEach(a => {{
        html += `<tr><td>${{a.date}}</td><td>${{formatNum(a.value)}}</td><td>${{formatNum(meanVal)}}</td><td class="anomaly">+${{a.pct}}%</td></tr>`;
    }});
    html += '</tbody></table><p class="note">检测阈值: 日均 + 2倍标准差</p>';
    container.innerHTML = html;
}}
buildAnomalyTable();
</script>
</body>
</html>"""


def main():
    parser = argparse.ArgumentParser(description='Token用量分析工具')
    parser.add_argument('files', nargs='+', help='CSV文件路径')
    parser.add_argument('-o', '--output', default='report.html', help='输出HTML文件路径')
    args = parser.parse_args()

    # 验证文件存在
    for f in args.files:
        if not Path(f).exists():
            print(f'错误: 文件不存在 - {f}', file=sys.stderr)
            sys.exit(1)

    print(f'加载 {len(args.files)} 个CSV文件...')
    df = load_csv(args.files)
    print(f'共 {len(df)} 条记录, 时间范围: {df["日期"].min()} ~ {df["日期"].max()}')

    print('生成分析报告...')
    chart_data = gen_chart_data(df)
    html = generate_html(df, chart_data)

    Path(args.output).write_text(html, encoding='utf-8')
    print(f'报告已生成: {args.output}')


if __name__ == '__main__':
    main()