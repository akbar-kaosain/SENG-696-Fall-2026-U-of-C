package com.example.bench;

import static org.junit.Assert.*;

import org.junit.Test;

public class TemperatureConverterTest {
    private final TemperatureConverter t = new TemperatureConverter();

    @Test
    public void allConversions() {
        assertEquals(212.0, t.convert(100, "C", "F"), 1e-9);
        assertEquals(273.15, t.convert(0, "C", "K"), 1e-9);
        assertEquals(0.0, t.convert(32, "F", "C"), 1e-9);
        assertEquals(373.15, t.convert(212, "F", "K"), 1e-9);
        assertEquals(-273.15, t.convert(0, "K", "C"), 1e-9);
        assertEquals(80.33, t.convert(300, "K", "F"), 1e-9);
    }

    @Test
    public void sameUnitIsIdentity() {
        assertEquals(25.0, t.convert(25, "C", "C"), 1e-9);
    }

    @Test(expected = IllegalArgumentException.class)
    public void unknownUnit() {
        t.convert(1, "X", "X");
    }

    @Test(expected = IllegalArgumentException.class)
    public void unknownTarget() {
        t.convert(1, "C", "X");
    }

    @Test(expected = IllegalArgumentException.class)
    public void belowAbsoluteZero() {
        t.convert(-300, "C", "K");
    }
}
