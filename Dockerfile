FROM python:3.12-slim

# fiona's bundled GDAL links against system libexpat, absent from slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends libexpat1 \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir uv

WORKDIR /app
COPY pyproject.toml ./
COPY fgb_featureserver ./fgb_featureserver
RUN uv pip install --system .

# FGBs are synced from the bucket at startup (or mount a volume at /data)
ENV FGB_DIR=/data
RUN mkdir -p /data

COPY start.sh refresh.py ./
RUN chmod +x start.sh
EXPOSE 8080
CMD ["./start.sh"]
