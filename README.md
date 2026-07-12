# Freight Demand Forecasting

A Machine Learning project to predict future freight/truck demand for logistics companies. Helps in better route planning and reducing empty truck runs.

## 📌 Problem Statement
Logistics companies face issues with fluctuating freight demand. This project forecasts demand for the next 30 days using historical shipment data to optimize trucks and inventory.

## 🚀 Key Features
- **Data Cleaning**: Processed `data.xlsx` and `users.xlsx`
- **Exploratory Data Analysis**: Found seasonal trends and peak routes
- **ML Model**: Used RandomForestRegressor for demand prediction
- **Web Interface**: Flask app where user enters route/date to get forecast

## 🛠️ Tech Stack
**Language**: Python  
**Libraries**: pandas, numpy, scikit-learn, matplotlib, Flask  
**Tools**: Jupyter Notebook, VS Code

## 📊 Dataset
- `data.xlsx`: Historical freight records with date, origin, destination, weight
- `users.xlsx`: Customer and route details

## ⚙️ How to Run
1. Install dependencies
```bash
pip install pandas numpy scikit-learn flask matplotlib
