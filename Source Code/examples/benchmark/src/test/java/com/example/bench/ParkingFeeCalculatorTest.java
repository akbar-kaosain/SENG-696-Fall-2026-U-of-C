package com.example.bench;

import static org.junit.Assert.*;

import org.junit.Test;

public class ParkingFeeCalculatorTest {
    private final ParkingFeeCalculator p = new ParkingFeeCalculator();

    @Test
    public void firstFifteenMinutesFree() {
        assertEquals(0.0, p.fee(10, false, false), 1e-9);
        assertEquals(0.0, p.fee(15, false, false), 1e-9);
        assertEquals(2.5, p.fee(16, false, false), 1e-9);
    }

    @Test
    public void hourlyRatesAndDailyCap() {
        assertEquals(5.0, p.fee(61, false, false), 1e-9);
        assertEquals(20.0, p.fee(600, false, false), 1e-9);
        assertEquals(3.0, p.fee(120, true, false), 1e-9);
    }

    @Test
    public void multipleDays() {
        assertEquals(20.0, p.fee(1440, false, false), 1e-9);
        assertEquals(22.5, p.fee(1450, false, false), 1e-9);
    }

    @Test
    public void electricDiscount() {
        assertEquals(2.5, p.fee(120, false, true), 1e-9);
        assertEquals(12.75, p.fee(2 * 1440 + 30, true, true), 1e-9);
    }

    @Test(expected = IllegalArgumentException.class)
    public void negativeMinutes() {
        p.fee(-1, false, false);
    }
}
