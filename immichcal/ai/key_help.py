"""How someone gets their own API key for each cloud provider: shown on a public Paper Folk's
Settings page, where people bring their own keys. Checked against each provider's own pages
in December 2026; the links go to the provider, so they stay right when the steps move."""

KEY_HELP = {
    "gemini": {
        "signup": "https://aistudio.google.com/apikey",
        "steps": [
            "Open <a href=\"https://aistudio.google.com/apikey\" target=\"_blank\" rel=\"noopener\">Google AI Studio → API keys</a> "
            "and sign in with a Google account.",
            "Click <b>Create API key</b>, and choose (or create) a project for it.",
            "Image models aren't in the free tier: set up <b>billing</b> for that project "
            "(<a href=\"https://ai.google.dev/gemini-api/docs/billing\" target=\"_blank\" rel=\"noopener\">how</a>).",
            "Copy the key and paste it below.",
        ],
        "cap": "In AI Studio, set a monthly <b>spend cap</b> on the project, so it can never cost more than you choose.",
    },
    "openai": {
        "signup": "https://platform.openai.com/api-keys",
        "steps": [
            "Open the <a href=\"https://platform.openai.com/api-keys\" target=\"_blank\" rel=\"noopener\">OpenAI platform → API keys</a> "
            "and sign in or sign up. (This is separate from a ChatGPT subscription.)",
            "Add some credit under <a href=\"https://platform.openai.com/settings/organization/billing\" target=\"_blank\" "
            "rel=\"noopener\">Billing</a>.",
            "GPT Image needs a <b>verified organisation</b>: under "
            "<a href=\"https://platform.openai.com/settings/organization/general\" target=\"_blank\" rel=\"noopener\">Organization → "
            "General</a>, click <b>Verify Organization</b> (<a href=\"https://help.openai.com/en/articles/10910291-api-organization-verification\" "
            "target=\"_blank\" rel=\"noopener\">what that involves</a>).",
            "Click <b>Create new secret key</b>, copy it (it's shown only once) and paste it below.",
        ],
        "cap": "Set a monthly budget under <a href=\"https://platform.openai.com/settings/organization/limits\" target=\"_blank\" "
               "rel=\"noopener\">Limits</a>; prepaid credit also stops when it runs out.",
    },
    "flux": {
        "signup": "https://dashboard.bfl.ai/",
        "steps": [
            "Open the <a href=\"https://dashboard.bfl.ai/\" target=\"_blank\" rel=\"noopener\">Black Forest Labs dashboard</a> "
            "and sign up.",
            "Buy some <b>credits</b>: the API only works with a credit balance.",
            "Under <b>API keys</b>, click <b>Create Key</b>, give it a name such as Paper Folk, and copy it at once: "
            "it's shown only once.",
            "Paste it below.",
        ],
        "cap": "Credits are paid in advance, so it can't cost more than you've bought.",
    },
    "grok": {
        "signup": "https://console.x.ai/",
        "steps": [
            "Open the <a href=\"https://console.x.ai/\" target=\"_blank\" rel=\"noopener\">xAI console</a> and sign in.",
            "Buy some <b>prepaid credits</b> under Billing.",
            "Under <b>API Keys</b>, click <b>Create API key</b>, copy it and paste it below.",
        ],
        "cap": "Leave the invoiced billing limit at $0, so only your prepaid credits are used. Grok also charges for "
               "requests it blocks.",
    },
    "openrouter": {
        "signup": "https://openrouter.ai/settings/keys",
        "steps": [
            "Open <a href=\"https://openrouter.ai/\" target=\"_blank\" rel=\"noopener\">OpenRouter</a> and sign up "
            "(Google, GitHub or email).",
            "Buy some <b>credits</b> under <a href=\"https://openrouter.ai/settings/credits\" target=\"_blank\" "
            "rel=\"noopener\">Settings → Credits</a>: image models aren't free.",
            "Under <a href=\"https://openrouter.ai/settings/keys\" target=\"_blank\" rel=\"noopener\">Settings → API Keys</a>, "
            "click <b>Create API Key</b>, name it Paper Folk, and copy it at once: it's shown only once.",
            "Paste it below and pick a model. One key works for all of them.",
        ],
        "cap": "Credits are paid in advance, and when you create the key you can give it its own <b>credit limit</b> "
               "(<a href=\"https://openrouter.ai/docs/api-reference/limits\" target=\"_blank\" rel=\"noopener\">how "
               "limits work</a>), so it can't spend more than you choose.",
    },
}
