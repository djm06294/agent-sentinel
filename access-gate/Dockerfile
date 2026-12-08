# 접근 게이트 이미지. 빌드 컨텍스트는 저장소 루트 (admin_api 정책 엔진을 같이 쓴다).
FROM python:3.13.5-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /service
COPY access-gate/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt && useradd --create-home sentinel
COPY admin-backend/admin_api ./admin_api
COPY access-gate/access_gate ./access_gate
USER sentinel
EXPOSE 8002
CMD ["uvicorn", "access_gate.main:app", "--host", "0.0.0.0", "--port", "8002", "--proxy-headers"]
