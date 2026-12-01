package com.example.bench;

import static org.junit.Assert.*;

import org.junit.Test;

public class TextStatisticsTest {
    private final TextStatistics t = new TextStatistics();
    private static final String TEXT = "The cat and the hat. The end!";

    @Test
    public void counts() {
        assertEquals(7, t.wordCount(TEXT));
        assertEquals(5, t.uniqueWordCount(TEXT));
        assertEquals(2, t.sentenceCount(TEXT));
        assertEquals(2, t.wordCount("Hello world"));
        assertEquals(1, t.sentenceCount("Hello world"));
    }

    @Test
    public void punctuationRuns() {
        assertEquals(3, t.sentenceCount("Wait... what?! Yes."));
        assertEquals(3, t.wordCount("Wait... what?! Yes."));
    }

    @Test
    public void mostFrequentAndTies() {
        assertEquals("the", t.mostFrequentWord(TEXT));
        assertEquals("a", t.mostFrequentWord("b a b a"));
    }

    @Test
    public void averageLength() {
        assertEquals(3.0, t.averageWordLength(TEXT), 1e-9);
        assertEquals(4.5, t.averageWordLength("don't stop"), 1e-9);
    }

    @Test
    public void emptyAndNull() {
        assertEquals(0, t.wordCount(null));
        assertEquals(0, t.uniqueWordCount(null));
        assertNull(t.mostFrequentWord(null));
        assertEquals(0.0, t.averageWordLength(null), 1e-9);
        assertEquals(0, t.sentenceCount(null));
        assertEquals(0, t.wordCount(""));
        assertEquals(0, t.sentenceCount("   "));
        assertEquals(0.0, t.averageWordLength(""), 1e-9);
    }
}
