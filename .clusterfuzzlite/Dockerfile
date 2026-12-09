FROM gcr.io/oss-fuzz-base/base-builder-python@sha256:6b2f6c504b8f1972a30b8df0336fd24fb39b74a237bb58d82a9b47fd48685c21
COPY . $SRC/desktop-control-nexus
WORKDIR $SRC/desktop-control-nexus
COPY .clusterfuzzlite/build.sh $SRC/
