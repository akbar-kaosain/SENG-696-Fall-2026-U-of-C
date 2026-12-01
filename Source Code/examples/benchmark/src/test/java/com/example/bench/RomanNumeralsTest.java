package com.example.bench;

import static org.junit.Assert.*;

import org.junit.Test;

public class RomanNumeralsTest {
    private final RomanNumerals r = new RomanNumerals();

    @Test
    public void toRomanExamples() {
        assertEquals("I", r.toRoman(1));
        assertEquals("IV", r.toRoman(4));
        assertEquals("IX", r.toRoman(9));
        assertEquals("XIV", r.toRoman(14));
        assertEquals("XL", r.toRoman(40));
        assertEquals("XC", r.toRoman(90));
        assertEquals("CD", r.toRoman(400));
        assertEquals("MCMXCIV", r.toRoman(1994));
        assertEquals("MMXXIV", r.toRoman(2024));
        assertEquals("MMMCMXCIX", r.toRoman(3999));
    }

    @Test
    public void roundTripAllValues() {
        for (int i = 1; i < 4000; i++) {
            assertEquals(i, r.fromRoman(r.toRoman(i)));
        }
    }

    @Test(expected = IllegalArgumentException.class)
    public void zeroIsOutOfRange() {
        r.toRoman(0);
    }

    @Test(expected = IllegalArgumentException.class)
    public void fourThousandIsOutOfRange() {
        r.toRoman(4000);
    }

    @Test(expected = IllegalArgumentException.class)
    public void emptyNumeral() {
        r.fromRoman("");
    }

    @Test(expected = IllegalArgumentException.class)
    public void badNumeral() {
        r.fromRoman("ABC");
    }
}
