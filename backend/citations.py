"""Map provider records to the same fields as a manually entered citation."""
import re
from html.parser import HTMLParser
from xml.etree import ElementTree as ET


def tidy(value):
    return " ".join(str(value or "").replace("\0", "").split())


def doi(value):
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", tidy(value), flags=re.I)
    if re.fullmatch(r"10\.\d{4,9}/\S+", text) and not {".", ".."}.intersection(text.split("/")):
        return text.lower()
    return ""


def year(value):
    match = re.search(r"\b(?:1[5-9]|20|21)\d{2}\b", tidy(value))
    return match[0] if match else ""


def names(authors):
    return "; ".join(name for name in authors if name)


def xml_text(node, path):
    part = node.find(path)
    return tidy("".join(part.itertext())) if part is not None else ""


def pubmed_records(content):
    # PubMed uses an external DTD. No custom entity declarations are needed.
    if b"<!ENTITY" in content.upper():
        raise ValueError("Unexpected XML")
    root = ET.fromstring(content)
    if root.tag != "PubmedArticleSet" or root.find("ERROR") is not None:
        raise ValueError("Unexpected PubMed response")
    for item in root:
        if item.tag == "PubmedArticle":
            record = item.find("MedlineCitation")
            article = record.find("Article")
            journal = xml_text(article, "Journal/Title")
            date = xml_text(article, "Journal/JournalIssue/PubDate/Year") or xml_text(
                article, "Journal/JournalIssue/PubDate/MedlineDate")
        elif item.tag == "PubmedBookArticle":
            record = article = item.find("BookDocument")
            journal = xml_text(article, "Book/BookTitle")
            date = xml_text(article, "Book/PubDate/Year")
        else:
            continue
        authors = []
        for author in article.findall("AuthorList/Author"):
            first = xml_text(author, "ForeName") or xml_text(author, "Initials")
            authors.append(xml_text(author, "CollectiveName") or tidy(
                f'{first} {xml_text(author, "LastName")} {xml_text(author, "Suffix")}'))
        parts = []
        for block in article.findall("Abstract/AbstractText"):
            label = block.get("Label")
            text = tidy("".join(block.itertext()))
            if text:
                parts.append(f"{label}: {text}" if label else text)
        title = xml_text(article, "ArticleTitle")
        if not title and item.tag == "PubmedBookArticle":
            title = journal
        identifier = (xml_text(item, "PubmedData/ArticleIdList/ArticleId[@IdType='doi']")
                      or xml_text(record, "ArticleIdList/ArticleId[@IdType='doi']")
                      or xml_text(article, "ELocationID[@EIdType='doi']"))
        yield {
            "source": "PubMed", "title": title,
            "year": year(date or xml_text(article, "ArticleDate/Year")), "journal": journal,
            "authors": names(authors), "pmid": xml_text(record, "PMID"),
            "doi": doi(identifier), "abstract": "\n\n".join(parts),
        }


class PlainText(HTMLParser):
    """Crossref abstracts can contain JATS paragraphs and inline markup."""
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.split(":")[-1] in ("p", "title", "br", "sec"):
            self.parts.append(" ")

    def handle_data(self, data):
        self.parts.append(data)


def plain(value):
    if not value:
        return ""
    parser = PlainText()
    parser.feed(value)
    parser.close()
    return tidy("".join(parser.parts))


def crossref_record(work):
    date = work.get("published") or work.get("published-print") or work.get("published-online") or {}
    authors = [tidy(a.get("name")) or tidy(f'{a.get("given", "")} {a.get("family", "")}')
               for a in work.get("author") or []]
    return {
        "source": "Crossref", "title": plain((work.get("title") or [""])[0]),
        "year": year(date.get("date-parts")), "authors": names(authors),
        "journal": plain((work.get("container-title") or [""])[0]),
        "doi": doi(work.get("DOI")), "abstract": plain(work.get("abstract")),
    }


def openalex_record(work):
    ids = work.get("ids") or {}
    code = tidy(work.get("id")).rstrip("/").split("/")[-1]
    pmid = tidy(ids.get("pmid")).rstrip("/").split("/")[-1]
    journal = (work.get("primary_location") or {}).get("source") or {}
    authors = [tidy((a.get("author") or {}).get("display_name")) or tidy(a.get("raw_author_name"))
               for a in work.get("authorships") or []]
    # Each word has a list of positions. Sorting these pairs also preserves repeated words.
    index = work.get("abstract_inverted_index") or {}
    positions = sorted((i, word) for word, offsets in index.items() for i in offsets if type(i) is int)
    return {
        "source": "OpenAlex", "title": plain(work.get("title") or work.get("display_name")),
        "year": year(work.get("publication_year")), "journal": tidy(journal.get("display_name")),
        "authors": names(authors), "abstract": tidy(" ".join(word for _, word in positions)),
        "doi": doi(work.get("doi") or ids.get("doi")), "pmid": pmid if pmid.isdecimal() else "",
        "openalex": code if re.fullmatch(r"W[0-9]{1,20}", code) else "",
    }
