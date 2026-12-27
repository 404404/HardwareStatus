FROM scratch
ARG PREVIEW_REVISION
LABEL org.opencontainers.image.revision=$PREVIEW_REVISION
COPY preview.test /preview.test
COPY web /app/web
COPY --chown=65532:65532 preview-data /preview-data
ENV HARDWARESTATUS_TOPOLOGY_PREVIEW=1 HARDWARESTATUS_PREVIEW_WEB=/app/web HARDWARESTATUS_PREVIEW_DATA=/preview-data GOTMPDIR=/tmp GIN_MODE=release
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/preview.test", "-test.run=^TestTopologyPreviewServer$", "-test.timeout=0"]
