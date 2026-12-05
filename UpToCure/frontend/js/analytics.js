import { config } from './config.js';

const onProductionHost = (config.analyticsHosts || []).includes(window.location.hostname);

if (onProductionHost && config.googleAnalyticsId && !config.googleAnalyticsId.includes('XXXX')) {
    const script = document.createElement('script');
    script.async = true;
    script.src = `https://www.googletagmanager.com/gtag/js?id=${config.googleAnalyticsId}`;
    document.head.appendChild(script);

    window.dataLayer = window.dataLayer || [];
    window.gtag = function gtag() { window.dataLayer.push(arguments); };
    window.gtag('js', new Date());
    window.gtag('config', config.googleAnalyticsId);
}
