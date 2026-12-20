# Pinned official base verified in the 2026-12-20 TransitFeedWatch build.
ARG PYTHON_IMAGE=python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14
FROM ${PYTHON_IMAGE} AS validation
WORKDIR /src
COPY safebundle.py capture_http.py ./
RUN python -m compileall -q .

FROM ${PYTHON_IMAGE} AS runtime
ARG REVISION=unknown
LABEL org.opencontainers.image.source="https://github.com/Mahad-afk/SafeBundle" \
      org.opencontainers.image.revision="${REVISION}"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home app
WORKDIR /app
COPY --from=validation /src/safebundle.py /src/capture_http.py ./
USER 10001:10001
ENTRYPOINT ["python", "/app/safebundle.py"]
CMD ["--help"]
