(() => {
  'use strict';

  const errorMessage = document.querySelector('.login-form .login-error-message');
  if (errorMessage) {
    window.setTimeout(() => {
      errorMessage.classList.remove('visible');
      errorMessage.setAttribute('aria-hidden', 'true');
    }, 5000);
  }

  const countdown = document.getElementById('ip-lockout-countdown');
  if (countdown) {
    const form = document.getElementById('login-form');
    const submitButton = form && form.querySelector('[type="submit"]');
    const message = form && form.querySelector('.ip-lockout-message');
    const deadline = Date.parse(countdown.dataset.until);

    if (Number.isFinite(deadline) && submitButton && message) {
      let countdownTimer = null;
      const updateCountdown = () => {
        const remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
        if (remaining === 0) {
          countdown.parentElement.textContent = 'Lockout ended. You can try signing in again.';
          message.textContent = 'The IP lockout period has ended. You can try signing in again.';
          submitButton.disabled = false;
          if (countdownTimer !== null) window.clearInterval(countdownTimer);
          return;
        }

        const hours = Math.floor(remaining / 3600);
        const minutes = Math.floor((remaining % 3600) / 60);
        const seconds = remaining % 60;
        countdown.textContent = [hours, minutes, seconds]
          .map((value) => String(value).padStart(2, '0'))
          .join(':');
      };

      updateCountdown();
      if (Date.now() < deadline) {
        countdownTimer = window.setInterval(updateCountdown, 1000);
      }
    }
  }

  const password = document.getElementById('id_password');
  const toggle = document.querySelector('[data-password-toggle]');

  if (!password || !toggle) return;

  const eyeIcon = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M2.5 12s3.3-6 9.5-6 9.5 6 9.5 6-3.3 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.5"/></svg>';
  const hiddenIcon = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="m3 3 18 18M10.6 6.2A10.5 10.5 0 0 1 12 6c6.2 0 9.5 6 9.5 6a16 16 0 0 1-2.7 3.3M6.2 6.3C3.8 7.9 2.5 12 2.5 12s3.3 6 9.5 6c1 0 1.9-.2 2.7-.5M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>';

  toggle.addEventListener('click', () => {
    const isVisible = password.type === 'text';
    password.type = isVisible ? 'password' : 'text';
    toggle.setAttribute('aria-pressed', String(!isVisible));
    toggle.setAttribute('aria-label', isVisible ? 'Show password' : 'Hide password');
    toggle.innerHTML = isVisible ? eyeIcon : hiddenIcon;
  });
})();
