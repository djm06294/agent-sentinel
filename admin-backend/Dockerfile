FROM python:3.13.5-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /service
COPY requirements*.txt ./
RUN pip install -r requirements-dev.txt && useradd --create-home sentinel
COPY --chown=sentinel:sentinel . .
USER sentinel
EXPOSE 8001
# 스키마 변경은 admin-migrate 서비스(소유자 계정)가 한다. 앱은 기동만 한다 (PR F)
CMD ["uvicorn", "admin_api.main:app", "--host", "0.0.0.0", "--port", "8001"]
