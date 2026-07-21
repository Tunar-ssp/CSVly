FROM python:3.12-slim

RUN pip install --no-cache-dir polars pyarrow numpy scikit-learn statsmodels

COPY server.py /srv/server.py

# non-root user; /work is a tmpfs mounted at run time
RUN useradd -m runner && mkdir -p /work && chown runner /work
USER runner

EXPOSE 8800
CMD ["python", "/srv/server.py"]
