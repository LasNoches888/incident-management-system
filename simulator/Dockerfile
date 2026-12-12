FROM python:3.12-slim
WORKDIR /app
COPY fleet.py sim_exporter.py zabbix_feeder.py ./
ENV PYTHONUNBUFFERED=1
CMD ["python", "sim_exporter.py"]
