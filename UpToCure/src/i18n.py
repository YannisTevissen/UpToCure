"""Server-side i18n.

Mirrors the strings needed for SEO-critical content in the templates (titles,
descriptions, navigation labels) so that crawlers see fully translated pages
without waiting for JavaScript.

Keep keys in sync with `frontend/js/i18n.js` where they overlap.
"""

from __future__ import annotations

SUPPORTED_LANGS = ("en", "fr", "zh")
DEFAULT_LANG = "en"

LANG_NAMES = {"en": "English", "fr": "Français", "zh": "简体中文"}
LANG_LOCALES = {"en": "en_US", "fr": "fr_FR", "zh": "zh_CN"}
# BCP 47 tags for <html lang> and hreflang: Chinese pages are Simplified Chinese.
LANG_TAGS = {"en": "en", "fr": "fr", "zh": "zh-Hans"}
# Short labels for the compact language link.
LANG_SHORT = {"en": "EN", "fr": "FR", "zh": "中文"}

STRINGS: dict[str, dict[str, str]] = {
    "site_name": {
        "en": "UpToCure",
        "fr": "UpToCure",
        "zh": "UpToCure",
    },
    "site_tagline": {
        "en": "Rare disease research, made accessible",
        "fr": "La recherche sur les maladies rares, accessible à tous",
        "zh": "让罕见病研究触手可及",
    },
    "site_description": {
        "en": "UpToCure is a free, open-source hub of up-to-date research summaries on rare diseases. Each report cites peer-reviewed publications, clinical trials, and leading institutions.",
        "fr": "UpToCure est un portail libre et open source de synthèses de recherche actualisées sur les maladies rares. Chaque rapport cite des publications évaluées par les pairs, des essais cliniques et les institutions de référence.",
        "zh": "UpToCure 是一个免费、开源的罕见病最新研究综述平台。每份报告均引用同行评审文献、临床试验和权威机构的资料。",
    },
    "home_title": {
        "en": "UpToCure — Rare Disease Research Hub",
        "fr": "UpToCure — Centre d'information sur la recherche sur les maladies rares",
        "zh": "UpToCure — 罕见病研究中心",
    },
    "home_h1": {
        "en": "Source-linked research on rare diseases",
        "fr": "La recherche sur les maladies rares, avec ses sources",
        "zh": "附带来源的罕见病研究综述",
    },
    "home_intro": {
        "en": "{count} plain-language summaries of research, clinical trials and new therapies, refreshed every month. Every claim links to its source.",
        "fr": "{count} synthèses en langage clair de la recherche, des essais cliniques et des nouvelles thérapies, mises à jour chaque mois. Chaque affirmation renvoie à sa source.",
        "zh": "{count} 份通俗易懂的综述，涵盖研究进展、临床试验和新疗法，每月更新。每一项内容都附有来源链接。",
    },
    "home_facts": {
        "en": "{sources} sources cited · last updated {date}",
        "fr": "{sources} sources citées · mis à jour le {date}",
        "zh": "引用来源 {sources} 篇 · 最近更新 {date}",
    },
    "featured_heading": {
        "en": "Recently updated",
        "fr": "Mis à jour récemment",
        "zh": "最近更新",
    },
    "browse_heading": {
        "en": "Browse all reports",
        "fr": "Parcourir tous les rapports",
        "zh": "浏览全部报告",
    },
    "browse_filter_placeholder": {
        "en": "Filter by disease name",
        "fr": "Filtrer par nom de maladie",
        "zh": "按疾病名称筛选",
    },
    "browse_jump_label": {
        "en": "Jump to letter",
        "fr": "Aller à la lettre",
        "zh": "跳转到字母",
    },
    "trust_banner": {
        "en": "Written by an AI research agent. Check the cited sources before acting on anything here.",
        "fr": "Rédigé par un agent de recherche IA. Vérifiez les sources citées avant d’agir.",
        "zh": "本站综述由 AI 研究智能体撰写。采取任何行动前，请先核实所引用的来源。",
    },
    "all_reports_heading": {
        "en": "All disease reports",
        "fr": "Tous les rapports",
        "zh": "全部疾病报告",
    },
    "search_placeholder": {
        "en": "Search by disease name",
        "fr": "Rechercher une maladie",
        "zh": "按疾病名称搜索",
    },
    "nav_methodology": {
        "en": "Methodology",
        "fr": "Méthodologie",
        "zh": "方法说明",
    },
    "skip_to_content": {
        "en": "Skip to content",
        "fr": "Aller au contenu",
        "zh": "跳到正文",
    },
    "search_title": {
        "en": "Search rare disease reports",
        "fr": "Rechercher des rapports sur les maladies rares",
        "zh": "搜索罕见病报告",
    },
    "search_results_for": {
        "en": "Results for “{query}”",
        "fr": "Résultats pour « {query} »",
        "zh": "“{query}”的搜索结果",
    },
    "search_no_results": {
        "en": "No report covers this yet. You can ask for one below.",
        "fr": "Aucun rapport ne traite encore ce sujet. Vous pouvez en demander un ci-dessous.",
        "zh": "目前还没有关于此主题的报告。您可以在下方申请。",
    },
    "search_closest": {
        "en": "No exact match. Closest reports:",
        "fr": "Pas de correspondance exacte. Rapports les plus proches :",
        "zh": "没有完全匹配的结果。最接近的报告：",
    },
    "search_mentions": {
        "en": "Reports that mention “{query}”",
        "fr": "Rapports qui mentionnent « {query} »",
        "zh": "提到“{query}”的报告",
    },
    "search_request_cta": {
        "en": "Request a report on “{query}”",
        "fr": "Demander un rapport sur « {query} »",
        "zh": "申请关于“{query}”的报告",
    },
    "report_back": {
        "en": "← Back to all reports",
        "fr": "← Retour à tous les rapports",
        "zh": "← 返回全部报告",
    },
    "report_meta_published": {
        "en": "Last updated",
        "fr": "Mis à jour le",
        "zh": "最后更新",
    },
    "badge_updated": {
        "en": "Recently updated",
        "fr": "Mis à jour récemment",
        "zh": "最近更新",
    },
    "report_meta_model": {
        "en": "Generated by",
        "fr": "Généré par",
        "zh": "生成模型",
    },
    "request_submit": {
        "en": "Send request",
        "fr": "Envoyer la demande",
        "zh": "提交申请",
    },
    "close": {
        "en": "Close",
        "fr": "Fermer",
        "zh": "关闭",
    },
    "report_related": {
        "en": "More disease reports",
        "fr": "Plus de rapports",
        "zh": "更多疾病报告",
    },
    "report_language_alt": {
        "en": "Also available in",
        "fr": "Disponible également en",
        "zh": "其他语言版本",
    },
    "request_report_cta": {
        "en": "Don't see your disease? Request a report",
        "fr": "Votre maladie n'apparaît pas ? Demandez un rapport",
        "zh": "没有找到您关注的疾病？申请一份报告",
    },
    "disclaimer": {
        "en": "Reports are generated by an AI agent and may contain inaccuracies. Always verify with the cited sources and consult a healthcare professional for medical decisions.",
        "fr": "Les rapports sont générés par un agent IA et peuvent contenir des inexactitudes. Vérifiez toujours auprès des sources citées et consultez un professionnel de santé pour toute décision médicale.",
        "zh": "报告由 AI 智能体生成，可能存在不准确之处。请务必通过所引用的来源进行核实，医疗决策请咨询专业医务人员。",
    },
    "methodology_link": {
        "en": "Read our methodology",
        "fr": "Lire notre méthodologie",
        "zh": "阅读我们的方法说明",
    },
    "not_found_title": {
        "en": "Page not found",
        "fr": "Page introuvable",
        "zh": "页面未找到",
    },
    "not_found_body": {
        "en": "The page you are looking for does not exist or has moved.",
        "fr": "La page que vous cherchez n'existe pas ou a été déplacée.",
        "zh": "您访问的页面不存在或已被移动。",
    },
    "footer_copyright": {
        "en": "© Yannis Tevissen. Open source on GitHub",
        "fr": "© Yannis Tevissen. Open source sur GitHub",
        "zh": "© Yannis Tevissen · 在 GitHub 上开源",
    },
    "report_title": {
        "en": "{name}: Latest Research & Clinical Trials ({year}) | UpToCure",
        "fr": "{name} : recherche et essais cliniques récents ({year}) | UpToCure",
        "zh": "{name}：最新研究与临床试验（{year}）| UpToCure",
    },
    "toc_heading": {
        "en": "On this page",
        "fr": "Sur cette page",
        "zh": "本页内容",
    },
    "og_subtitle": {
        "en": "Latest research, treatments and clinical trials",
        "fr": "Recherche, traitements et essais cliniques récents",
        "zh": "最新研究、治疗与临床试验",
    },
    "methodology_title": {
        "en": "Methodology",
        "fr": "Méthodologie",
        "zh": "方法说明",
    },
    "methodology_description": {
        "en": "How UpToCure generates, translates, and publishes its rare disease research reports.",
        "fr": "Comment UpToCure génère, traduit et publie ses rapports de recherche sur les maladies rares.",
        "zh": "UpToCure 如何生成、翻译和发布罕见病研究报告。",
    },
    "nav_language": {
        "en": "Language",
        "fr": "Langue",
        "zh": "语言",
    },
}


def normalise_lang(lang: str | None) -> str:
    if not lang:
        return DEFAULT_LANG
    code = lang.lower().split("-")[0]
    return code if code in SUPPORTED_LANGS else DEFAULT_LANG


def t(key: str, lang: str, **kwargs) -> str:
    entry = STRINGS.get(key, {})
    text = entry.get(lang) or entry.get(DEFAULT_LANG) or key
    return text.format(**kwargs) if kwargs else text
