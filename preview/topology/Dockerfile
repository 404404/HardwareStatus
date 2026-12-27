FROM scratch
COPY preview.test /preview.test
COPY web /app/web
ENV HARDWARESTATUS_TOPOLOGY_PREVIEW=1 HARDWARESTATUS_PREVIEW_WEB=/app/web GOTMPDIR=/tmp GIN_MODE=release
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/preview.test", "-test.run=^TestTopologyPreviewServer$", "-test.timeout=0"]
