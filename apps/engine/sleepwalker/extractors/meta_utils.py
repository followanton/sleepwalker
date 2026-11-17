import re
from typing import Optional, Dict


def extract_standard_meta(html: Optional[str]) -> Dict[str, Optional[str]]:
    """Extract standard meta tags (title, description, viewport, charset)."""
    if not html:
        return {"title": None, "description": None, "viewport": None, "charset": None}

    title = None
    description = None
    viewport = None
    charset = None

    try:
        from bs4 import BeautifulSoup  # type: ignore

        # lxml only: html.parser is quadratic on some malformed input.
        soup = BeautifulSoup(html, "lxml")

        if soup:
            # Extract title
            title_tag = soup.find("title")
            if title_tag and title_tag.string:
                title = title_tag.string.strip()

            # Extract description
            desc_tag = soup.find("meta", attrs={"name": "description"})
            if desc_tag:
                desc_content = desc_tag.get("content")
                if desc_content:
                    description = str(desc_content).strip()

            # Extract viewport
            viewport_tag = soup.find("meta", attrs={"name": "viewport"})
            if viewport_tag:
                viewport_content = viewport_tag.get("content")
                if viewport_content:
                    viewport = str(viewport_content).strip()

            # Extract charset
            charset_tag = soup.find("meta", attrs={"charset": True})
            if charset_tag:
                charset_attr = charset_tag.get("charset")
                if charset_attr:
                    charset = str(charset_attr).strip()
            else:
                # Try http-equiv charset
                http_equiv_tag = soup.find("meta", attrs={"http-equiv": "Content-Type"})
                if http_equiv_tag:
                    content = http_equiv_tag.get("content", "")
                    if "charset=" in str(content):
                        match = re.search(
                            r"charset=([^;\s]+)", str(content), re.IGNORECASE
                        )
                        if match:
                            charset = match.group(1).strip()

    except Exception:
        pass

    return {
        "title": title,
        "description": description,
        "viewport": viewport,
        "charset": charset,
    }
