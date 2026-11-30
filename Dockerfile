# Override only for a trusted prebuilt scientific environment to reuse dependencies.
ARG SCIENTIFIC_BASE=python:3.11-slim
FROM ${SCIENTIFIC_BASE}
USER root
WORKDIR /opt/sudnext
ENV PYTHONPATH=/opt/sudnext/backend/src PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 \
    PYTHONUNBUFFERED=1 MPLBACKEND=Agg SUDNEXT_DATA=/data HOME=/tmp \
    YOLO_CONFIG_DIR=/data/runtime/yolo MPLCONFIGDIR=/data/runtime/matplotlib \
    OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 MKL_NUM_THREADS=2
RUN python -c "import cv2; import pyvista" || (apt-get update && apt-get install -y --no-install-recommends libgl1 libegl1 libglib2.0-0 libfontconfig1 libfreetype6 && rm -rf /var/lib/apt/lists/*)
RUN python -c "import torch; import torchvision" || pip install --no-cache-dir torch==2.7.1 torchvision==0.22.1 --index-url https://download.pytorch.org/whl/cpu
COPY backend/requirements.txt /tmp/sudnext-requirements.txt
RUN pip install --no-cache-dir -r /tmp/sudnext-requirements.txt
COPY backend backend
COPY frontend/dist frontend/dist
COPY resources resources
COPY models models
RUN python -c "from sudnext.server import app; from sudnext.core.analysis import analyze; print(app.title)"
RUN mkdir -p /data && chown 10001:10001 /data
USER 10001:10001
EXPOSE 8092
CMD ["python","-m","uvicorn","sudnext.server:app","--host","0.0.0.0","--port","8092","--no-access-log"]
