from datetime import date, datetime, timedelta, timezone
import unittest
from unittest.mock import Mock

from research_agents import (Article, EventConflictReviewerAgent, EventExtractor,
                             EvidenceReviewerAgent, PageReader, TimelineEditor,
                             TopicRelevanceAgent)


def article(*paragraphs, url="https://example.org/history"):
    return Article("History", url, "Example", "2022-01-01", list(paragraphs))


def dates(*paragraphs):
    return [e["event_date"] for e in EventExtractor().extract(article(*paragraphs))]


class DateTests(unittest.TestCase):
    def test_named_dates_and_precision(self):
        self.assertEqual(dates(
            "On 14 July 1789, the crowds entered the fortress.",
            "The institute opened on Sept. 4, 1982 and expanded later.",
            "The track was finished in 1991.",
            "The telescope began operating on 2000-02-29."), [
                "1789-07-14", "1982-09-04", "1991", "2000-02-29"])

    def test_no_article_wide_year_inference(self):
        self.assertEqual(dates(
            "A survey was completed in 1998.",
            "In 1998, the district also released a separate report.",
            "The vote took place on October 12.",
            "A second vote was held on October 12, 2007."), [
                "1998", "1998", "2007-10-12"])

    def test_identifiers_counts_and_citations(self):
        for text in [
            "The satellite catalogue lists Kosmos 1101 and Kosmos 2014.",
            "The candidate received 1983 votes in the district.",
            "The study enrolled participants in 1250 cases.",
            "The expedition covered 1450 km before reaching the coast.",
            "The excavation was dated to around 1150 BCE.",
            "Updated March 8, 2023 by the news desk.",
            "The match was scheduled for March 3, 2021 but was cancelled.",
            "The original fee was equivalent to 500 dollars in 2015.",
            "The report can be downloaded from https://example.org/2022-01-10.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(dates(text), [])

    def test_comparison_is_not_a_second_event(self):
        self.assertEqual(dates("In May 1789, the council held its first meeting since February 1614."), ["1789"])
        self.assertEqual(dates("The winter was the worst since 1709."), [])

    def test_impossible_ambiguous_and_future_dates(self):
        tomorrow = datetime.now(timezone.utc).date() + timedelta(days=1)
        for value in ["February 29, 2023", "31 April 2019", "03/04/2020", "2020-14-01",
                      tomorrow.isoformat(), "December 21, 2999", "16 May 1420 BC"]:
            with self.subTest(value=value):
                self.assertEqual(dates(f"The ceremony took place on {value}."), [])
        self.assertEqual(dates("The ceremony was held on 23/08/2014.",
                               "The station opened on 08/23/2014."), ["2014-08-23"] * 2)

    def test_adjacent_sentences_keep_their_own_dates(self):
        text = ("The festival opened on April 9, 2011.The theatre reopened on May 3, 2012."
                " A separate fair was held in 2015.")
        events = EventExtractor().extract(article(text))
        self.assertEqual([e["event_date"] for e in events], ["2011-04-09", "2012-05-03", "2015"])
        self.assertNotIn("2011", events[1]["context"])
        self.assertEqual(len(TimelineEditor.review(events, date(2012, 1, 1), date(2012, 12, 31))), 1)

    def test_navigation_tables_do_not_supply_dates(self):
        session = Mock()
        session.get.return_value.text = """
          <article><p>The community library opened on May 15, 1972 after years of planning.</p>
          <table class="navbox"><tr><td>Other historic buildings</td>
          <td>The unrelated school opened on 18 June 1503.</td></tr></table></article>"""
        session.get.return_value.url = "https://example.org/library"
        result = PageReader(session).read(dict(url=session.get.return_value.url, publisher="Example",
                                              source_kind="Wikipedia article", title="Library", published_at=""))
        self.assertEqual(dates(*result.paragraphs), ["1972-05-15"])

    def test_mismatched_day_fails_evidence_check(self):
        source = article("The treaty was signed on April 18, 1919.")
        event, = EventExtractor().extract(source)
        event["event_date"] = "1919-04-19"
        self.assertEqual(EvidenceReviewerAgent().review([event], [source])[0], [])

    def test_distinct_stages_are_not_conflicting_dates(self):
        events = EventExtractor().extract(article(
            "The city railway opened on June 8, 1890.",
            "The city railway expanded on July 1, 1900."))
        _, conflicts = EventConflictReviewerAgent().review(events, "city railway")
        self.assertEqual(conflicts, [])
        events.extend(EventExtractor().extract(article(
            "The city railway opened on June 9, 1890.", url="https://example.org/second")))
        _, conflicts = EventConflictReviewerAgent().review(events, "city railway")
        self.assertEqual(conflicts, ["1890-06-08", "1890-06-09"])

    def test_numeric_topic_terms_cannot_match_a_calendar_day_alone(self):
        relevance = TopicRelevanceAgent("Voyager 2")
        self.assertFalse(relevance.is_relevant_event({"context": "A separate event took place on 2 May 1969."}))
        self.assertTrue(relevance.is_relevant_event({"context": "Voyager 2 reached the planet."}))
        self.assertFalse(relevance.is_relevant_event({
            "source_kind": "Wikipedia article", "source_url": "https://en.wikipedia.org/wiki/Voyager_2",
            "context": "Voyager 1 crossed the boundary on 2 May 2005."}))
        self.assertTrue(TopicRelevanceAgent("New York City").is_relevant_event({"context": "NYC expanded."}))
