# Token Analysier

MiniMax API 账单 Token 用量分析工具。

## 功能

- 从 MiniMax API 账单 CSV 生成交互式 HTML 分析报告
- 支持多文件合并分析
- 图表使用 Chart.js 渲染

## 分析维度

- **每日/小时级趋势** - Token 消耗与调用次数
- **接口分布** - cache-read、cache-create、chatcompletion-v2 等
- **Cache 效率** - 命中率趋势分析
- **模型消耗** - 按模型统计 Token 与调用
- **异常检测** - 日均 + 2 倍标准差阈值

## 使用

```bash
# 激活虚拟环境
source .venv/bin/activate

# 分析单文件
python analyze.py export_bill_xxx.csv -o report.html

# 分析多文件
python analyze.py bill1.csv bill2.csv -o report.html
```

## 输出

生成 `report.html`，包含：

- 概览卡片 (总消耗、日均、峰值、调用次数等)
- 每日 Token 消耗趋势图
- 每日调用次数趋势图
- 小时级热力图
- 接口分析 (Token/调用次数)
- Cache 效率分析
- 模型消耗对比
- 异常检测表格

## 数据格式

CSV 必含列：

| 列名 | 说明 |
|------|------|
| 消费时间 | 格式: `2026-05-22 23:00-24:00` |
| 输入消费数 | 输入 Token 数 |
| 输出消费数 | 输出 Token 数 |
| 总消费数 | 总 Token 数 |
| 消费接口 | 如 `cache-read(Text API)` |
| 消费模型 | 如 `MiniMax-M2.7` |