const menu = document.querySelector('.menu');
const nav = document.querySelector('#nav');
function showMenu(open) {
  menu.setAttribute('aria-expanded', open);
  nav.classList.toggle('open', open);
}
menu.addEventListener('click', () => {
  const open = !nav.classList.contains('open');
  showMenu(open);
  if (open) nav.querySelector('a').focus({preventScroll:true});
});
document.addEventListener('click', event => {
  if (!menu.contains(event.target)) showMenu(false);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && nav.classList.contains('open')) {
    showMenu(false);
    menu.focus();
  }
});

// Keep the platform-specific URLs in the download cards, including the versioned DMG.
function suggestDownload() {
  const ua = navigator.userAgent;
  if (/Android|iPhone|iPad/.test(ua) || (/Mac OS X/.test(ua) && navigator.maxTouchPoints > 1)) return;
  const os = /Windows/.test(ua) ? 'Windows' : /Mac OS X/.test(ua) ? 'macOS' : /Linux/.test(ua) ? 'Linux' : '';
  const card = document.querySelector('.dl-card[data-os="' + os + '"]');
  if (!card) return;
  card.classList.add('mine');
  const button = document.querySelector('.intro .btn');
  const arm = os === 'Linux' && /aarch64|arm64/.test(ua);
  button.href = card.querySelector(arm ? '.note a' : '.btn').href;
  button.dataset.goatcounterClick = 'cta-download-' + (arm ? 'linux-arm' : os.toLowerCase());
  button.setAttribute('aria-label', 'Download free for ' + os + (arm ? ' ARM' : ''));
  button.title = button.getAttribute('aria-label');
}
suggestDownload();

function dismiss(event) {
  if (event.target === this || event.target.closest('[data-close]')) this.close();
}
function showDialog(dialog) {
  dialog.addEventListener('click', dismiss);
  dialog.showModal();
}

document.querySelectorAll('.zoom').forEach(button => {
  button.addEventListener('click', () => {
    const image = button.querySelector('img').cloneNode();
    image.loading = 'eager';
    const dialog = document.createElement('dialog');
    const close = document.createElement('button');
    close.textContent = '✕';
    close.setAttribute('aria-label', 'Close image');
    close.dataset.close = '';
    dialog.setAttribute('aria-label', image.alt);
    dialog.append(close, image);
    document.body.append(dialog);
    dialog.addEventListener('close', () => dialog.remove());
    showDialog(dialog);
  });
});
const trailer = document.querySelector('#trailer');
if (trailer) {
  const player = trailer.querySelector('video');
  document.querySelector('[data-trailer]').addEventListener('click', () => {
    showDialog(trailer);
    player.play().catch(() => {}); // Native player controls remain available.
  });
  trailer.addEventListener('close', () => player.pause());
}

const sections = document.querySelectorAll('[data-shot]');
sections.forEach(section => section.addEventListener('toggle', () => {
  if (!section.open) return;
  sections.forEach(other => { if (other !== section) other.open = false; });
  const shot = document.querySelector('.screen img');
  shot.src = 'img/' + section.dataset.shot + '.jpg';
  shot.alt = section.dataset.alt;
}));

async function copyText(button, text) {
  const original = button.textContent;
  try {
    button.disabled = true;
    await navigator.clipboard.writeText(text);
    button.textContent = 'Copied';
    setTimeout(() => {
      button.textContent = original;
      button.disabled = false;
    }, 1800);
  } catch {
    button.disabled = false;
    window.prompt('Copy this text', text);
  }
}
document.querySelectorAll('[data-copy]').forEach(button => {
  button.addEventListener('click', () => copyText(button, document.getElementById(button.dataset.copy).textContent));
});

const demo = document.querySelector('.demo-video');
if (demo) {
  const chapters = document.querySelectorAll('[data-time]');
  chapters.forEach(chapter => chapter.addEventListener('click', () => {
    demo.currentTime = Number(chapter.dataset.time);
    demo.play().catch(() => {});
  }));
  demo.addEventListener('timeupdate', () => {
    const active = [...chapters].reverse().find(b => Number(b.dataset.time) <= demo.currentTime);
    chapters.forEach(b => b.classList.toggle('active', b === active));
  });
}
