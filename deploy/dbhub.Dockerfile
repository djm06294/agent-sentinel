# DBHub 1.5.0를 서버 내부에서 HTTP로 띄운다. 외부 포트는 열지 않는다.
# 연결 2개: 읽기 전용(sentinel_biz_ro), 읽기·쓰기(sentinel_biz_rw). 설정은 dbhub-entrypoint.sh가 만든다.
FROM node:22-slim
RUN npm install -g @bytebase/dbhub@1.5.0 && npm cache clean --force
COPY dbhub-entrypoint.sh /usr/local/bin/dbhub-entrypoint.sh
USER node
EXPOSE 8080
CMD ["/usr/local/bin/dbhub-entrypoint.sh"]
