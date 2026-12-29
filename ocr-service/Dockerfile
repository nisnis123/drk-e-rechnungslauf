# Install the original Microsoft Core Fonts package for this deployment.
# Its EULA and original distribution must accompany the fonts; see docs/PDF-BRIEFPAPIER.md.
FROM python:3.15-slim-trixie AS arial-fonts
RUN apt-get update && apt-get install -y --no-install-recommends cabextract ca-certificates curl && rm -rf /var/lib/apt/lists/*
RUN mkdir /original /arial && \
    curl --fail --location --retry 3 --max-time 60 --max-filesize 1048576 --proto '=https' \
        https://downloads.sourceforge.net/corefonts/arial32.exe -o /original/arial32.exe && \
    echo '85297a4d146e9c87ac6f74822734bdee5f4b2a722d7eaa584b7f2cbf76f478f6  /original/arial32.exe' | sha256sum -c - && \
    cabextract --directory=/arial /original/arial32.exe && \
    test -s /arial/Arial.TTF && test -s /arial/Arialbd.TTF && \
    test -s /arial/Ariali.TTF && test -s /arial/Arialbi.TTF

FROM python:3.15-slim-trixie AS tesseract-build
RUN apt-get update && apt-get install -y --no-install-recommends \
    cmake ninja-build g++ pkg-config libgtest-dev libleptonica-dev tesseract-ocr-deu tesseract-ocr-eng tesseract-ocr-osd
ADD --checksum=sha256:0344a7f4dee60cb59aa3898537db71e704657e7ed5d1ab3d4abf21f15c8a6cdd \
    https://codeload.github.com/tesseract-ocr/tesseract/tar.gz/refs/tags/5.5.6 /tmp/tesseract.tar.gz
COPY ocr-service/validation/tesseract_security_tests.cmake /tmp/security-tests.cmake
RUN mkdir /src && tar -xzf /tmp/tesseract.tar.gz --strip-components=1 -C /src && \
    printf '\ninclude(/tmp/security-tests.cmake)\n' >> /src/CMakeLists.txt && \
    cmake -S /src -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DBUILD_SHARED_LIBS=OFF -DBUILD_TRAINING_TOOLS=OFF -DBUILD_TESTS=OFF \
        -DDISABLE_ARCHIVE=ON -DDISABLE_CURL=ON -DGRAPHICS_DISABLED=ON && \
    cmake --build /build --parallel 2 && ctest --test-dir /build --output-on-failure && \
    DESTDIR=/install cmake --install /build

# The worker only reads local PDFs. Keep Debian's patched Poppler source
# and package metadata, but leave out URL loading and the other CLI tools.
FROM python:3.15-slim-trixie AS poppler-build
WORKDIR /src
RUN sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get install -y --no-install-recommends \
        cmake ninja-build g++ dpkg-dev pkg-config libfontconfig1-dev libfreetype-dev \
        libjpeg-dev libopenjp2-7-dev libpng-dev libtiff-dev liblcms2-dev zlib1g-dev && \
    apt-get source poppler
RUN cd poppler-*/ && \
    cmake -S . -B /build -G Ninja -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_CXX_FLAGS="$(dpkg-buildflags --get CPPFLAGS) $(dpkg-buildflags --get CXXFLAGS)" \
        -DCMAKE_EXE_LINKER_FLAGS="$(dpkg-buildflags --get LDFLAGS)" \
        -DBUILD_SHARED_LIBS=OFF -DENABLE_LIBCURL=OFF -DENABLE_NSS3=OFF -DENABLE_GPGME=OFF \
        -DENABLE_QT5=OFF -DENABLE_QT6=OFF -DENABLE_GLIB=OFF -DENABLE_CPP=OFF \
        -DENABLE_BOOST=OFF -DENABLE_UNSTABLE_API_ABI_HEADERS=OFF && \
    cmake --build /build --parallel 2 --target pdftotext pdftoppm
# The layout tests use pdftohtml to inspect the embedded fonts and text boxes.
RUN cmake --build /build --parallel 2 --target pdftohtml && cd poppler-*/ && \
    mkdir -p /pkg/DEBIAN /pkg/usr/bin /pkg/usr/share/doc/poppler-utils-offline && \
    install -s /build/utils/pdftotext /build/utils/pdftoppm /build/utils/pdftohtml /pkg/usr/bin/ && \
    cp debian/copyright /pkg/usr/share/doc/poppler-utils-offline/ && \
    version=$(dpkg-parsechangelog -S Version) && \
    deps=$(dpkg-shlibdeps -O /pkg/usr/bin/*) && \
    printf '%s\n' 'Package: poppler-utils-offline' "Source: poppler ($version)" "Version: $version+offline1" \
        "Architecture: $(dpkg --print-architecture)" "Depends: ${deps#shlibs:Depends=}" \
        'Maintainer: DRK Rechnungslauf' 'Description: Local PDF extraction and rendering without curl' \
        > /pkg/DEBIAN/control && dpkg-deb --build /pkg /poppler.deb

FROM python:3.15-slim-trixie

RUN --mount=type=bind,from=poppler-build,source=/poppler.deb,target=/tmp/poppler.deb \
    apt-get update && apt-get upgrade -y --no-install-recommends && \
    apt-get install -y --no-install-recommends ghostscript /tmp/poppler.deb libleptonica6 default-jre-headless fonts-dejavu-core && \
    pdftotext -v && pdftoppm -v && pdftohtml -v && ! ldconfig -p | grep -q libcurl && \
    rm -rf /var/lib/apt/lists/*

# Only the OCR executable, config, reviewed language data and licenses enter
# the runtime. No training tools, libarchive/libxml2 or compiler; Tesseract's
# curl integration is disabled as well.
COPY --from=tesseract-build /install/usr/local/bin/tesseract /usr/local/bin/tesseract
COPY --from=tesseract-build /install/usr/local/share/tessdata/ /usr/local/share/tessdata/
COPY --from=tesseract-build /usr/share/tesseract-ocr/5/tessdata/deu.traineddata /usr/share/tesseract-ocr/5/tessdata/eng.traineddata /usr/share/tesseract-ocr/5/tessdata/osd.traineddata /usr/local/share/tessdata/
COPY --from=tesseract-build /src/LICENSE /usr/local/share/licenses/tesseract/LICENSE
COPY --from=tesseract-build /usr/share/doc/tesseract-ocr-deu/copyright /usr/local/share/licenses/tesseract/language-data-copyright
ENV TESSDATA_PREFIX=/usr/local/share/tessdata
RUN timeout 10 tesseract --version && timeout 10 tesseract --list-langs && \
    sha256sum /usr/local/share/tessdata/*.traineddata > /usr/local/share/licenses/tesseract/language-data.sha256

WORKDIR /app

COPY ocr-service/ocrmypdf/requirements.txt ocr-service/ocrmypdf/requirements.lock.txt backend/omit_imagemath.py ./
RUN pip install --no-cache-dir -r requirements.lock.txt && pip check && \
    python -I omit_imagemath.py && \
    pip uninstall -y setuptools wheel pip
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
