# DBHub 1.5.0를 서버 내부에서 HTTP로 띄운다. 외부 포트는 열지 않는다.
# 연결 2개: 읽기 전용(sentinel_biz_ro), 읽기·쓰기(sentinel_biz_rw). 설정은 dbhub-entrypoint.sh가 만든다.
FROM node:22-slim
RUN npm install -g @bytebase/dbhub@1.5.0 && npm cache clean --force
COPY dbhub-entrypoint.sh /usr/local/bin/dbhub-entrypoint.sh
USER node
EXPOSE 8080
# sh를 명시한다. node 이미지의 엔트리포인트는 실행 비트가 없는 파일을 node로 실행해 버린다
# (git에서 이 파일은 644로 관리되어 서버 체크아웃에도 실행 비트가 없다)
CMD ["sh", "/usr/local/bin/dbhub-entrypoint.sh"]
