/* AmarPay customer payment UI: language switch, 15-minute timer, page title. */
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

  /* 15-minute countdown shared across the invoice, payment and receipt pages. */
  var timerEl = document.getElementById('countdownTimer');
  var token = document.body.dataset.invoiceToken || '';
  var deadlineKey = 'amarpay_deadline:' + (token || 'session');
  var deadline = 0;

  if (token) {
    try {
      var stored = sessionStorage.getItem(deadlineKey);
      if (stored && /^\d+$/.test(stored)) {
        deadline = parseInt(stored, 10);
      } else {
        deadline = Date.now() + TIMER_MS;
        sessionStorage.setItem(deadlineKey, String(deadline));
      }
    } catch (error) {
      deadline = Date.now() + TIMER_MS;
    }
  } else {
    deadline = Date.now() + TIMER_MS;
  }

  function renderTimer() {
    if (!timerEl) return;
    var remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    var mins = String(Math.floor(remaining / 60)).padStart(2, '0');
    var secs = String(remaining % 60).padStart(2, '0');
    timerEl.textContent = formatDigits(mins + ':' + secs, currentLang);
    var box = timerEl.closest('.gateway-timer');
    if (box) box.classList.toggle('is-expired', remaining <= 0);
  }

  if (timerEl) {
    renderTimer();
    setInterval(renderTimer, 1000);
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
