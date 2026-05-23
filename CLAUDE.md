# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Token usage analyzer for AI API billing data. Currently contains raw billing exports from MiniMax API (coding_plan account).

## Data Format

Billing CSV (`export_bill_*.csv`) columns:
- 消费账号 (Account), 接口密钥名称 (API Key Name), 消费接口 (API Endpoint)
- 消费模型 (Model), 消费金额 (Cost), 代金券后消费金额 (Cost after coupon)
- 输入消费数 (Input tokens), 输出消费数 (Output tokens), 总消费数 (Total tokens)
- 消费时间 (Time period, hourly), 消费结果 (Status)

Common API endpoints: `cache-read`, `cache-create`, `chatcompletion-v2`
Primary model: MiniMax-M2.7

## Project Status

No application code exists yet. The project is in data collection/analysis phase.
