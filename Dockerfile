# FROM python:latest

# ENV TZ=Asia/Kolkata
# RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# RUN apt-get update && apt-get install -y \
#     wget curl gnupg ca-certificates cron \
#     libglib2.0-0 libnss3 libnspr4 libatk1.0-0 \
#     libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 \
#     libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
#     libgbm1 libasound2 libpango-1.0-0 libpangocairo-1.0-0 \
#     && rm -rf /var/lib/apt/lists/*

# WORKDIR /app

# COPY requirements.txt .
# RUN pip install -r requirements.txt
# RUN playwright install chromium
# RUN playwright install-deps chromium

# COPY . .

# # Load crontab
# RUN apt-get update && apt-get install -y cron
# COPY crontab /etc/cron.d/autoscreener
# RUN chmod 0644 /etc/cron.d/autoscreener
# RUN crontab /etc/cron.d/autoscreener

# COPY start.sh /start.sh
# RUN chmod +x /start.sh

# CMD ["./start.sh"]






# # Build stage: install dependencies
# FROM python:3.11-slim as builder

# WORKDIR /tmp

# # Install build dependencies only in builder stage
# RUN apt-get update && apt-get install -y --no-install-recommends \
#     gcc g++ make libssl-dev libffi-dev python3-dev \
#     && rm -rf /var/lib/apt/lists/*

# # Copy and install Python dependencies
# COPY requirements.txt .
# RUN pip install --user --no-cache-dir -r requirements.txt

# # Runtime stage: minimal base image
# FROM python:3.11-slim

# ENV TZ=Asia/Kolkata

# WORKDIR /app

# # Set timezone
# RUN ln -snf /usr/share/zoneinfo/$TZ /etc/localtime && echo $TZ > /etc/timezone

# # Install runtime dependencies only (no build tools)
# RUN apt-get update && apt-get install -y --no-install-recommends \
#     wget curl gnupg ca-certificates cron \
#     libglib2.0-0 libnss3 libnspr4 libatk1.0-0 \
#     libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 \
#     libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
#     libgbm1 libasound2 libpango-1.0-0 libpangocairo-1.0-0 \
#     && rm -rf /var/lib/apt/lists/*

# # Copy Python packages from builder
# COPY --from=builder /root/.local /root/.local

# # Install Playwright and chromium (in runtime stage to keep deps)
# RUN playwright install chromium && \
#     playwright install-deps chromium && \
#     apt-get clean && rm -rf /var/lib/apt/lists/*

# # Copy application files
# COPY requirements.txt .
# COPY crontab /etc/cron.d/autoscreener
# COPY start.sh /start.sh
# COPY . .

# # Setup crontab
# RUN chmod 0644 /etc/cron.d/autoscreener && \
#     crontab /etc/cron.d/autoscreener && \
#     chmod +x /start.sh

# CMD ["./start.sh"]






FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc g++ make libssl-dev libffi-dev python3-dev \
    wget curl gnupg ca-certificates cron \
    libglib2.0-0 libnss3 libnspr4 libatk1.0-0 \
    libatk-bridge2.0-0 libcups2 libdrm2 libxkbcommon0 \
    libxcomposite1 libxdamage1 libxfixes3 libxrandr2 \
    libgbm1 libasound2 libpango-1.0-0 libpangocairo-1.0-0 \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir -r requirements.txt

RUN playwright install chromium && \
    playwright install-deps chromium

COPY . .

COPY crontab /etc/cron.d/autoscreener
RUN chmod 0644 /etc/cron.d/autoscreener
RUN crontab /etc/cron.d/autoscreener

COPY start.sh /start.sh
RUN chmod +x /start.sh

CMD ["./start.sh"]