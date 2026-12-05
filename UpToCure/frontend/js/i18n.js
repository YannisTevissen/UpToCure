// Minimal client-side i18n.
// Server-rendered pages already ship in the right language; this module only
// supplies a handful of UI strings that the JS needs (share menu, status
// messages, dialogs, …). The active language is read from <html lang="…">.

const STRINGS = {
    en: {
        loading: 'Loading…',
        noReports: 'No reports available yet in this language.',
        loadError: 'Reports could not load. Try again in a minute.',
        requestSuccess: 'Request received. If it is accepted, the report is added in an upcoming daily update.',
        requestError: 'The request did not go through. Try again.',
        requestRateLimited: 'Too many requests from this network. Try again in an hour.',
        searchPlaceholder: 'Search reports',
        share: 'Share', shareLinkedIn: 'LinkedIn', shareX: 'X',
        shareEmail: 'Email', shareCopy: 'Copy link',
        copied: 'Link copied to clipboard',
        contents: 'Contents', backToTop: 'Back to top',
    },
    fr: {
        loading: 'Chargement…',
        noReports: 'Aucun rapport disponible dans cette langue pour le moment.',
        loadError: 'Échec du chargement des rapports. Veuillez réessayer plus tard.',
        requestSuccess: 'Demande reçue. Si elle est acceptée, le rapport sera ajouté lors d’une prochaine mise à jour quotidienne.',
        requestError: 'Une erreur s\'est produite. Veuillez réessayer.',
        requestRateLimited: 'Trop de demandes. Veuillez réessayer plus tard.',
        searchPlaceholder: 'Rechercher un rapport',
        share: 'Partager', shareLinkedIn: 'LinkedIn', shareX: 'X',
        shareEmail: 'Email', shareCopy: 'Copier le lien',
        copied: 'Lien copié dans le presse-papiers',
        contents: 'Sommaire', backToTop: 'Retour en haut',
    },
    zh: {
        loading: '加载中…',
        noReports: '该语言暂无报告。',
        loadError: '报告加载失败，请稍后重试。',
        requestSuccess: '申请已收到。如获通过，报告将在近期的每日更新中添加。',
        requestError: '提交申请时出错，请重试。',
        requestRateLimited: '请求过于频繁，请稍后重试。',
        searchPlaceholder: '搜索报告',
        share: '分享', shareLinkedIn: 'LinkedIn', shareX: 'X',
        shareEmail: '电子邮件', shareCopy: '复制链接',
        copied: '链接已复制到剪贴板',
        contents: '目录', backToTop: '返回顶部',
    },
};

export function getCurrentLanguage() {
    // <html lang> holds a BCP 47 tag ("zh-Hans"); the app uses the base code.
    return (document.documentElement.lang || 'en').split('-')[0].toLowerCase();
}

export function t(key) {
    const lang = getCurrentLanguage();
    return (STRINGS[lang] && STRINGS[lang][key]) || STRINGS.en[key] || key;
}

export function initLanguageSwitcher() {
    const select = document.querySelector('[data-language-switcher]');
    if (!select) return;
    select.addEventListener('change', () => {
        const url = select.selectedOptions[0]?.dataset.url;
        if (url) window.location.href = url;
    });
}
