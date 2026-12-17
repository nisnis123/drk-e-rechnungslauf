# Install the original Microsoft Core Fonts package for this deployment.
# Its EULA and original distribution must accompany the fonts; see docs/PDF-BRIEFPAPIER.md.
FROM python:3.11-slim-trixie AS arial-fonts
RUN apt-get update && apt-get install -y --no-install-recommends cabextract ca-certificates curl && rm -rf /var/lib/apt/lists/*
RUN mkdir /original /arial && \
    curl --fail --location --retry 3 --max-time 60 --max-filesize 1048576 --proto '=https' \
        https://downloads.sourceforge.net/corefonts/arial32.exe -o /original/arial32.exe && \
    echo '85297a4d146e9c87ac6f74822734bdee5f4b2a722d7eaa584b7f2cbf76f478f6  /original/arial32.exe' | sha256sum -c - && \
    cabextract --directory=/arial /original/arial32.exe && \
    test -s /arial/Arial.TTF && test -s /arial/Arialbd.TTF && \
    test -s /arial/Ariali.TTF && test -s /arial/Arialbi.TTF

FROM python:3.11-slim-trixie AS tesseract-build
RUN apt-get update && apt-get install -y --no-install-recommends \
    cmake ninja-build g++ git pkg-config libgtest-dev libleptonica-dev tesseract-ocr-deu tesseract-ocr-eng tesseract-ocr-osd
ADD --checksum=sha256:9218e62793116d42a9f6d14cd9348518b27f382096eea3d0f2d1a24616bb5884 \
    https://codeload.github.com/tesseract-ocr/tesseract/tar.gz/refs/tags/5.5.3 /tmp/tesseract.tar.gz
# Upstream fixes published after 5.5.3, including their own regression cases.
ADD --checksum=sha256:1b80580e4d3e33f9f4d31e3f88cddbf2a7ede75408d2ccc4159ece6acbcd4b46 \
    https://github.com/tesseract-ocr/tesseract/commit/8b0574680f3b22f246ade6a4c8e3029104255c63.patch /patches/01-intproto.patch
ADD --checksum=sha256:21af537b323ccfd44501ec07b54476580c8132499de2bd5014ddbff46cc114dd \
    https://github.com/tesseract-ocr/tesseract/commit/103dc134eb36411ddc6833ec20aa2c76795bd0ff.patch /patches/02-fullyconnected.patch
ADD --checksum=sha256:8bfd76c5dbe80249ad48152d286fc87fcefd8a57129099413a70476321cb7feb \
    https://github.com/tesseract-ocr/tesseract/commit/2d04d640db2e8c7e3bab2369d599343b5a8b8443.patch /patches/03-unicharset.patch
ADD --checksum=sha256:81cfeadb66eaaa62215963f4eb613212da3b153cac3685e1c8b8b6d19a9e6980 \
    https://github.com/tesseract-ocr/tesseract/commit/1bda5079b1c8a7e25f523486837426903d29ce84.patch /patches/04-normproto.patch
ADD --checksum=sha256:fe931cd9ccc6787ef22076d9b12507b6429043e0f7792272bdbc8e3c47cacf41 \
    https://github.com/tesseract-ocr/tesseract/commit/56e09ca12e751623fe796ce1554ce704bffd2ef0.patch /patches/05-genericvector.patch
COPY ocr-service/validation/tesseract_security_tests.cmake /tmp/security-tests.cmake
COPY ocr-service/validation/rebase_tesseract_patch.py /tmp/rebase-patch.py
RUN mkdir /src && tar -xzf /tmp/tesseract.tar.gz --strip-components=1 -C /src && \
    python /tmp/rebase-patch.py && \
    cd /src && for patch_file in /patches/*.patch; do \
        git apply --check --include='src/**' --include='unittest/*.cc' "$patch_file" && \
        git apply --include='src/**' --include='unittest/*.cc' "$patch_file" || exit 1; done && \
    printf '\ninclude(/tmp/security-tests.cmake)\n' >> /src/CMakeLists.txt && \
    cmake -S /src -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_SHARED_LIBS=OFF -DBUILD_TRAINING_TOOLS=OFF -DBUILD_TESTS=OFF \
        -DDISABLE_ARCHIVE=ON -DDISABLE_CURL=ON -DGRAPHICS_DISABLED=ON && \
    cmake --build /build --parallel 2 && ctest --test-dir /build --output-on-failure && \
    DESTDIR=/install cmake --install /build

FROM python:3.11-slim-trixie

RUN apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends ghostscript poppler-utils libleptonica6 default-jre-headless fonts-dejavu-core && \
    rm -rf /var/lib/apt/lists/*

# Only the OCR executable, config, reviewed language data and licenses enter
# the runtime. No training tools, libarchive/libxml2 or compiler; Tesseract's
# curl integration is disabled (other runtime libraries can still use libcurl).
COPY --from=tesseract-build /install/usr/local/bin/tesseract /usr/local/bin/tesseract
COPY --from=tesseract-build /install/usr/local/share/tessdata/ /usr/local/share/tessdata/
COPY --from=tesseract-build /usr/share/tesseract-ocr/5/tessdata/deu.traineddata /usr/share/tesseract-ocr/5/tessdata/eng.traineddata /usr/share/tesseract-ocr/5/tessdata/osd.traineddata /usr/local/share/tessdata/
COPY --from=tesseract-build /src/LICENSE /usr/local/share/licenses/tesseract/LICENSE
COPY --from=tesseract-build /patches/ /usr/local/share/licenses/tesseract/security-patches/
COPY --from=tesseract-build /usr/share/doc/tesseract-ocr-deu/copyright /usr/local/share/licenses/tesseract/language-data-copyright
ENV TESSDATA_PREFIX=/usr/local/share/tessdata
RUN timeout 10 tesseract --version && timeout 10 tesseract --list-langs && \
    sha256sum /usr/local/share/tessdata/*.traineddata > /usr/local/share/licenses/tesseract/language-data.sha256

WORKDIR /app

COPY ocr-service/ocrmypdf/requirements.txt ocr-service/ocrmypdf/requirements.lock.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt && pip uninstall -y setuptools wheel
COPY ocr-service/validation/install.py ocr-service/validation/patch_dependencies.py ocr-service/validation/manifest.json /tmp/validation-build/
RUN python /tmp/validation-build/install.py /opt/validation && rm -rf /tmp/validation-build

COPY ocr-service/ocrmypdf/__init__.py ocr-service/ocrmypdf/main.py ocr-service/ocrmypdf/document_worker.py ocr-service/ocrmypdf/llm.py ocr-service/ocrmypdf/ai_main.py ./ocrmypdf/
COPY backend/core/document_jobs.py backend/core/einvoice_extract.py backend/core/invoice_discounts.py backend/core/document_validation.py backend/core/request_limits.py backend/core/invoice_ids.py backend/core/ai_contract.py backend/core/bank_validation.py ./core/
COPY backend/core/invoice_document.py backend/core/invoice_xml.py backend/core/invoice_pdf.py backend/core/invoice_generation.py ./core/
COPY backend/core/invoice_units.py backend/core/invoice_units_de.json ./core/
COPY backend/core/pdf_hints.py ./core/
COPY backend/core/letterhead_schema.py backend/core/letterhead_worker.py backend/core/branding_limits.py ./core/
COPY backend/core/letterhead_fonts.py ./core/
COPY --from=arial-fonts /arial/Arial.TTF /arial/Arialbd.TTF /arial/Ariali.TTF /arial/Arialbi.TTF /usr/share/fonts/truetype/msttcorefonts/
COPY --from=arial-fonts /original/arial32.exe /usr/local/share/licenses/corefonts/arial32.exe
# Debian's core font package omits the italic and bold-italic faces.
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-extra && \
    rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1
RUN useradd --system --user-group --uid 10001 appuser
USER appuser
EXPOSE 5000
ENV OLLAMA_HOST="ollama"
ENV OLLAMA_PORT="11434"

CMD ["uvicorn", "ocrmypdf.main:app", "--host", "0.0.0.0", "--port", "5000", "--no-access-log"]
