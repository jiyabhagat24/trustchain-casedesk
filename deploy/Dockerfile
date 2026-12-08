FROM node:22-slim AS web
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM openpolicyagent/opa:1.23.0-static AS opa

FROM python:3.12-slim
RUN useradd -m -u 1000 user
WORKDIR /app
COPY --from=opa /opa /usr/local/bin/opa
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt pandas transformers \
 && pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY engine engine
COPY policy policy
COPY data data
COPY model .hf/us-appeals-model-more
COPY --from=web /app/web web
COPY start.sh ./
RUN chown -R user /app
USER user
ENV PUBLIC_DEMO=true SHOW_SAMPLE_CASES=true INCLUDE_FIXTURES=false
EXPOSE 7860
CMD ["sh", "start.sh"]
