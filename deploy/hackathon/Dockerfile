FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN useradd --uid 10001 --create-home demo
COPY --chown=demo:demo main.py scenarios.py premium_api.py premium_store.py sarvam_provider.py paytm_provider.py razorpay_provider.py plans.py \
     coach_access.py coach_drafts.py coach_studio.py workspace_features.py platform_auth.py platform_config.py \
     platform_store.py safety.py stripe_billing.py chess_coaching.py coach_marketplace.py engagement.py video_coach.py ./
COPY --chown=demo:demo workspace_web ./workspace_web
USER demo
ENV PORT=8080
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT} --no-access-log"]
