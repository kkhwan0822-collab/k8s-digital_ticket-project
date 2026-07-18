# NOTE: 이 Dockerfile은 PDF 원본에 텍스트로 남아있지 않아
# nginx.yaml / default.conf / html 폴더 구조를 근거로 표준적인 형태로
# 재구성한 것입니다. 실제 원본과 다를 수 있으니 사용 전 확인 바랍니다.
FROM nginx:alpine
COPY nginx/default.conf /etc/nginx/conf.d/default.conf
COPY html/ /usr/share/nginx/html/
EXPOSE 80
