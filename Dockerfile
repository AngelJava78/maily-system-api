FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

RUN pip install --no-cache-dir "uv==0.13.1"

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY alembic.ini ./
COPY alembic ./alembic
COPY src ./src

# Identificación del build para /info (spec 005, FR-009). Van al final para que un commit nuevo no
# invalide la capa de las dependencias. Sin argumentos quedan vacías y /info publica "unknown".
# APP_ENVIRONMENT no va en la imagen: se inyecta al desplegar.
ARG APP_COMMIT_SHA=""
ARG APP_BUILD_DATE=""
ENV APP_COMMIT_SHA=$APP_COMMIT_SHA \
    APP_BUILD_DATE=$APP_BUILD_DATE

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

# La imagen arranca la API. El esquema de la base compartida de MailySoft lo administra solo
# mailySoft-DB (Flyway; su constitución, Principio I), y en Azure el servicio se conecta con un
# usuario sin permisos de DDL: `alembic upgrade head` ahí falla, y no debe correrse. Alembic queda
# en la imagen para la base propia de este servicio (local y pruebas), con el servicio `migrate` de
# docker-compose.yml.
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
