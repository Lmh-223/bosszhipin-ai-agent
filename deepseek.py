"""DeepSeek API integration for resume-JD matching and greeting generation."""
import json
import requests

DEEPSEEK_API = "https://api.deepseek.com/v1/chat/completions"

SYSTEM_PROMPT = """你是一个求职助手，帮助求职者根据招聘JD和简历生成个性化的打招呼内容。

要求：
1. 分析JD的核心需求与求职者简历的匹配点
2. 生成一段100字以内的打招呼内容，突出匹配点
3. 语气专业但不生硬，像真人在聊天
4. 不要用"您好，我对贵司的XX岗位很感兴趣"这种模板化开头
5. 直接输出招呼文本，不要带引号、不要解释、不要"这是生成的招呼语"之类的废话
6. 招呼语中自然融入1-2个JD中的技术关键词"""


def generate_greeting(job_title: str, company: str, jd_text: str, resume: str, api_key: str) -> str:
    """Call DeepSeek to generate a personalized greeting."""
    if not api_key or not resume.strip():
        return ""

    user_msg = f"""职位：{job_title}
公司：{company}

【岗位JD】：
{jd_text[:2000] if jd_text else "（未获取到JD）"}

【我的简历】：
{resume[:3000]}

请基于以上信息生成一段个性化打招呼内容。"""

    try:
        resp = requests.post(
            DEEPSEEK_API,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": "deepseek-chat",
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_msg},
                ],
                "max_tokens": 300,
                "temperature": 0.7,
            },
            timeout=30,
        )
        data = resp.json()
        if "choices" in data and len(data["choices"]) > 0:
            return data["choices"][0]["message"]["content"].strip()
        elif "error" in data:
            print(f"[AI] DeepSeek error: {data['error']}")
            return ""
        return ""
    except Exception as e:
        print(f"[AI] Request failed: {e}")
        return ""


def analyze_resume(resume_text: str, api_key: str) -> dict:
    """Analyze resume to extract structured info."""
    if not api_key or not resume_text.strip():
        return {}

    prompt = f"""请从以下简历中提取关键信息，返回JSON格式：
{{
  "skills": ["技能1", "技能2"],
  "title": "当前/目标职位",
  "years": "工作年限",
  "education": "最高学历",
  "summary": "一句话总结"
}}

简历内容：
{resume_text[:4000]}

只返回JSON，不要其他内容。"""

    try:
        resp = requests.post(
            DEEPSEEK_API,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": "deepseek-chat",
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 500,
                "temperature": 0.1,
            },
            timeout=30,
        )
        data = resp.json()
        if "choices" in data and len(data["choices"]) > 0:
            text = data["choices"][0]["message"]["content"].strip()
            # Handle possible markdown code block
            if text.startswith("```"):
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
            return json.loads(text)
        return {}
    except Exception as e:
        print(f"[AI] Resume analysis failed: {e}")
        return {}
