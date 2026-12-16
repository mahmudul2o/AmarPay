/* AmarPay customer payment UI: language switch, 15-minute timer, status polling. */
(function () {
  'use strict';

  var LANG_KEY = 'amarpay_lang';
  var TIMER_MS = 15 * 60 * 1000;
  var bnDigits = ['০', '১', '২', '৩', '৪', '৫', '৬', '৭', '৮', '৯'];

  var currentLang = 'bn';
  try {
    if (localStorage.getItem(LANG_KEY) === 'en') currentLang = 'en';
  } catch (error) {
    currentLang = 'bn';
  }

  function formatDigits(text, lang) {
    if (lang !== 'bn') return text;
    return String(text).replace(/\d/g, function (digit) {
      return bnDigits[Number(digit)];
    });
  }

  function updateTitle() {
    var path = window.location.pathname + '';
    var numEl = document.querySelector('.invoice-number-pill');
    var number = numEl ? numEl.textContent.replace(/^#/, '').trim() : '';
    var kind = 'invoice';
    if (/\/receipt\/?$/.test(path)) kind = 'receipt';
    else if (/\/pay\//.test(path)) kind = 'pay';

    var names = {
      invoice: ['ইনভয়েস', 'Invoice'],
      pay: ['পেমেন্ট', 'Pay'],
      receipt: ['রিসিট', 'Receipt']
    };
    var label = names[kind][currentLang === 'bn' ? 0 : 1];
    document.title = number ? label + ' ' + number + ' · AmarPay' : 'AmarPay পেমেন্ট গেটওয়ে';
  }

  function applyLanguage(lang, persist) {
    currentLang = lang === 'en' ? 'en' : 'bn';
    if (persist !== false) {
      try {
        localStorage.setItem(LANG_KEY, currentLang);
      } catch (error) {}
    }

    document.documentElement.lang = currentLang;

    document.querySelectorAll('[data-bn-placeholder][data-en-placeholder]').forEach(function (el) {
      el.placeholder = currentLang === 'bn' ? el.dataset.bnPlaceholder : el.dataset.enPlaceholder;
    });

    var ariaBtn = document.getElementById('langToggleBtn');
    if (ariaBtn) {
      ariaBtn.setAttribute(
        'aria-label',
        currentLang === 'bn' ? 'ভাষা পরিবর্তন করুন / Switch language' : 'Switch language / ভাষা পরিবর্তন করুন'
      );
    }

    var pillBn = document.getElementById('langPillBn');
    var pillEn = document.getElementById('langPillEn');
    if (pillBn && pillEn) {
      pillBn.classList.toggle('is-active', currentLang === 'bn');
      pillEn.classList.toggle('is-active', currentLang === 'en');
    }

    updateTitle();
    renderTimer();
  }

  /* Server-backed 15-minute payment window. */
  var timerEl = document.getElementById('countdownTimer');
  var token = document.body.dataset.invoiceToken || '';
  var initialStatus = document.body.dataset.invoiceStatus || '';
  var deadline = Date.now() + TIMER_MS;
  var hasDeadline = false;

  if (document.body.dataset.remainingSeconds) {
    var remainingAtLoad = parseInt(document.body.dataset.remainingSeconds, 10);
    if (!isNaN(remainingAtLoad)) {
      deadline = Date.now() + Math.max(0, remainingAtLoad) * 1000;
      hasDeadline = true;
    }
  } else if (document.body.dataset.deadline) {
    var parsedDeadline = parseInt(document.body.dataset.deadline, 10);
    if (!isNaN(parsedDeadline)) {
      deadline = parsedDeadline;
      hasDeadline = true;
    }
  }

  var statusUrl = token ? '/i/' + encodeURIComponent(token) + '/status' : '';
  var lastStatusRequest = 0;

  function checkInvoiceStatus() {
    if (!statusUrl) return;
    lastStatusRequest = Date.now();
    fetch(statusUrl, { cache: 'no-store' })
      .then(function (response) {
        return response.ok ? response.json() : null;
      })
      .then(function (data) {
        if (!data || !data.status) return;
        if (data.redirect_url) {
          window.location.replace(data.redirect_url);
          return;
        }
        if (data.status !== initialStatus) {
          window.location.reload();
        }
      })
      .catch(function () {});
  }

  function renderTimer() {
    if (!timerEl) return;
    var remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    var mins = String(Math.floor(remaining / 60)).padStart(2, '0');
    var secs = String(remaining % 60).padStart(2, '0');
    timerEl.textContent = formatDigits(mins + ':' + secs, currentLang);
    var box = timerEl.closest('.gateway-timer');
    if (box) box.classList.toggle('is-expired', remaining <= 0);

    if (hasDeadline && remaining <= 0 && Date.now() - lastStatusRequest > 2000) {
      checkInvoiceStatus();
    }
  }

  if (timerEl) {
    renderTimer();
    setInterval(renderTimer, 1000);
  }

  if (statusUrl) {
    if (initialStatus === 'payment_submitted' || initialStatus === 'pending_review') {
      setInterval(checkInvoiceStatus, 5000);
    } else if (initialStatus === 'awaiting_payment' || initialStatus === 'overdue') {
      setInterval(checkInvoiceStatus, 10000);
    }
  }

  var toggleBtn = document.getElementById('langToggleBtn');
  if (toggleBtn) {
    toggleBtn.addEventListener('click', function () {
      applyLanguage(currentLang === 'bn' ? 'en' : 'bn', true);
    });
  }

  window.AmarPay = {
    getLanguage: function () { return currentLang; },
    formatDigits: function (text) { return formatDigits(text, currentLang); }
  };

  applyLanguage(currentLang, false);
})();
