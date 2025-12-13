# Predictive Maintenance Agent (n8n)

A real-world industrial automation agent built using **n8n**, **MySQL**, and **Docker** that detects machine anomalies from sensor data and automatically raises maintenance tickets with real-time alerts.

## 🚀 Features
- Webhook-based sensor ingestion
- Data preprocessing & normalization
- Sliding-window anomaly detection
- Automatic ticket creation
- Telegram alert notifications
- Dockerized local deployment

## 🧱 Architecture
Webhook → Preprocess → Store (MySQL) → Analyze → Decision → Ticket → Alert

## 🛠️ Tech Stack
- n8n (local, Docker)
- MySQL
- Telegram Bot API
- Docker Compose

## ▶️ How to Run
```bash
docker compose up -d
