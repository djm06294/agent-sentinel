# DBHub 1.5.0를 서버 내부에서 HTTP로 띄운다. 외부 포트는 열지 않는다.
# 접속 계정은 읽기 전용(sentinel_biz_ro, business-db/init/00_roles.sh)이다.
FROM node:22-slim
RUN npm install -g @bytebase/dbhub@1.5.0 && npm cache clean --force
USER node
EXPOSE 8080
# DBHUB_AUTH_TOKEN은 DBHub가 직접 읽는다 (Bearer 토큰 검사, 게이트 전용 토큰)
CMD ["sh", "-c", "exec dbhub --transport http --port 8080 --dsn \"postgres://${BUSINESS_RO_USER}:${BUSINESS_RO_PASSWORD}@business-db:5432/${BUSINESS_POSTGRES_DB}?sslmode=disable\""]
