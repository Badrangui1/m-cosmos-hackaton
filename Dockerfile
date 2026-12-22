FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
# Тусгай нөхцөлийн агент: зөвхөн код, загвар, журам (out/ нь volume)
COPY cosmos/agent/cosmos_sc ./cosmos/agent/cosmos_sc
COPY cosmos/agent/server.py ./cosmos/agent/server.py
COPY cosmos/procedures ./cosmos/procedures
RUN useradd --system app && mkdir -p /srv/data /srv/cosmos/agent/out && chown -R app /srv/data /srv/cosmos/agent/out
USER app
ENV TZ=Asia/Ulaanbaatar
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
