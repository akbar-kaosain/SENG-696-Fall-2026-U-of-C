package com.example.bench;

import static org.junit.Assert.*;

import org.junit.Test;

public class ShippingCostCalculatorTest {
    private final ShippingCostCalculator c = new ShippingCostCalculator();

    @Test
    public void weightBands() {
        assertEquals(5.0, c.cost(1, "LOCAL", false, 0), 1e-9);
        assertEquals(12.5, c.cost(3, "NATIONAL", false, 50), 1e-9);
        assertEquals(17.0, c.cost(10, "LOCAL", false, 0), 1e-9);
        assertEquals(58.0, c.cost(25, "INTERNATIONAL", false, 0), 1e-9);
    }

    @Test
    public void expressSurcharges() {
        assertEquals(59.63, c.cost(2, "INTERNATIONAL", true, 0), 1e-9);
        assertEquals(16.63, c.cost(1, "NATIONAL", true, 0), 1e-9);
    }

    @Test
    public void insuranceOnlyAboveOneHundred() {
        assertEquals(19.5, c.cost(4, "LOCAL", false, 500), 1e-9);
        assertEquals(5.0, c.cost(1, "LOCAL", false, 100), 1e-9);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNonPositiveWeight() {
        c.cost(0, "LOCAL", false, 0);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsUnknownZone() {
        c.cost(1, "MARS", false, 0);
    }
}
