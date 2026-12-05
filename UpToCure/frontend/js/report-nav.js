import { t } from './i18n.js';

/**
 * Phones: report pages run 10+ screens long and the table of contents sits at
 * the top only. Once it scrolls away, a "Contents" button opens the section
 * list (with the section being read marked) and a way back to the top.
 */
export function initReportNav() {
    const toc = document.querySelector('.report-toc');
    if (!toc || !('IntersectionObserver' in window)) return;
    const links = Array.from(toc.querySelectorAll('a[href^="#"]'));
    if (links.length < 3) return;

    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'toc-fab';
    button.hidden = true;
    button.setAttribute('aria-expanded', 'false');
    button.setAttribute('aria-controls', 'tocSheet');
    button.textContent = t('contents');

    const sheet = document.createElement('nav');
    sheet.id = 'tocSheet';
    sheet.className = 'toc-sheet';
    sheet.hidden = true;
    sheet.setAttribute('aria-label', t('contents'));

    const top = document.createElement('a');
    top.href = '#';
    top.textContent = t('backToTop');
    top.addEventListener('click', (e) => {
        e.preventDefault();
        close();
        window.scrollTo({ top: 0 });
    });
    sheet.appendChild(top);

    const copies = new Map();
    links.forEach((link) => {
        const copy = document.createElement('a');
        copy.href = link.getAttribute('href');
        copy.textContent = link.textContent;
        copy.addEventListener('click', () => close());
        sheet.appendChild(copy);
        copies.set(copy.getAttribute('href').slice(1), copy);
    });

    const open = () => {
        sheet.hidden = false;
        button.setAttribute('aria-expanded', 'true');
        (sheet.querySelector('[aria-current="true"]') || top).focus({ preventScroll: true });
    };
    function close() {
        sheet.hidden = true;
        button.setAttribute('aria-expanded', 'false');
    }
    button.addEventListener('click', () => (sheet.hidden ? open() : close()));
    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && !sheet.hidden) {
            close();
            button.focus();
        }
    });
    document.addEventListener('click', (e) => {
        if (!sheet.hidden && !sheet.contains(e.target) && e.target !== button) close();
    });

    document.body.append(sheet, button);

    // Show the button only once the table of contents is above the screen.
    new IntersectionObserver(([entry]) => {
        const past = !entry.isIntersecting && entry.boundingClientRect.top < 0;
        button.hidden = !past;
        if (!past) close();
    }).observe(toc);

    // Mark the section being read.
    const headings = Array.from(document.querySelectorAll('.report-body h2[id]')).filter((h) => copies.has(h.id));
    const seen = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
            if (!entry.isIntersecting) return;
            copies.forEach((copy) => copy.removeAttribute('aria-current'));
            copies.get(entry.target.id)?.setAttribute('aria-current', 'true');
        });
    }, { rootMargin: '0px 0px -70% 0px' });
    headings.forEach((h) => seen.observe(h));
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initReportNav);
} else {
    initReportNav();
}
