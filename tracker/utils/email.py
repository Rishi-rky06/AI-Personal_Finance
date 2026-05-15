# tracker/utils/email.py
import logging
from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import Mail
from django.conf import settings

logger = logging.getLogger(__name__)


def _send_email(to_email, subject, html_content):
    """
    Send an HTML email via SendGrid.
    Logs all outcomes — success and failure — for visibility.
    """
    if not to_email:
        logger.warning('[SendGrid] Skipped: no recipient email provided.')
        return

    api_key = getattr(settings, 'SENDGRID_API_KEY', '').strip()
    if not api_key:
        logger.error('[SendGrid] Skipped: SENDGRID_API_KEY is not set in settings.')
        return

    from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', None)
    if not from_email:
        logger.error('[SendGrid] Skipped: DEFAULT_FROM_EMAIL is not set in settings.')
        return

    try:
        message = Mail(
            from_email=from_email,
            to_emails=to_email,
            subject=subject,
            html_content=html_content,
        )
        sg = SendGridAPIClient(api_key)
        response = sg.send(message)

        if response.status_code in (200, 202):
            logger.info(f'[SendGrid] Email sent to {to_email} | Status: {response.status_code}')
        else:
            # Accepted by SendGrid but unexpected status — log the full response
            logger.warning(
                f'[SendGrid] Unexpected status for {to_email} | '
                f'Status: {response.status_code} | Body: {response.body}'
            )

    except Exception as e:
        logger.exception(f'[SendGrid] Failed to send to {to_email}: {e}')