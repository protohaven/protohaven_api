"""Functions invoking LLMs and passing prompts"""

from openai import OpenAI

from protohaven_api.config import get_config


def _act_on_content(directive, content):
    """Invoke GPT on sequential content and return the result"""
    client = OpenAI(api_key=get_config("openai/api_key"))
    response = client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "system", "content": directive}]
        + [{"role": "user", "content": c} for c in content],
    )
    return response.choices[0].message.content


def summarize_message_history(msgs):
    """Summarize history of chat messages"""
    return _act_on_content(
        "Create a summary for a newsletter about Protohaven, Pittsburgh’s Premier Makerspace, \
        using highlights from Discord chats. Each message includes the author's membership \
        status in brackets. The audience consists of Protohaven members and subscribers, so \
        emphasize activities at the shop that might entice more visits, especially projects, \
        events, and advice from Active member authors. Consider including discussions about \
        upcoming events, interesting projects, or practical advice shared among members. \
        Unrelated external projects by non-members should be categorically separate from \
        Protohaven shop work, for example under a clearly labeled 'External Projects' section. \
        Use simple and informal language. \
        Avoid empty LLM buzzwords like 'breakthrough' and 'innovation'; highlight the project and \
        not the reaction of the community to the project. \
        Focus on 2-3 major Protohaven topics, emphasizing recurring themes over isolated \
        comments. Integrate these insights directly into the content without introductory or \
        concluding remarks.",
        msgs,
    )


def summary_summarizer(summaries):
    """Summarizes a list of summaries using GPT."""
    return _act_on_content(
        "As a newsletter writer, distill and summarize the provided list of Discord channel \
        summaries. Aim to cover 4-6 key topics using simple and unembellished language. \
        Keep active-member shop projects and any non-member/external projects in separate \
        sections. Apply markdown formatting appropriately for clear and effective \
        communication. Focus on retaining essential information and present it casually.",
        summaries,
    )
