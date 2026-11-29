package com.example.shop;

import static org.junit.Assert.*;

import org.junit.Test;

public class InventoryManagerTest {
    @Test
    public void reserveReducesStock() {
        InventoryManager m = new InventoryManager();
        m.add("A", 5);
        assertTrue(m.reserve(new OrderItem("A", 1.0, 3, "TOY")));
        assertEquals(2, m.available("A"));
    }

    @Test
    public void cannotReserveMoreThanAvailableOrUnknown() {
        InventoryManager m = new InventoryManager();
        m.add("A", 1);
        assertFalse(m.reserve(new OrderItem("A", 1.0, 2, "TOY")));
        assertFalse(m.reserve(new OrderItem("Z", 1.0, 1, "TOY")));
        assertFalse(m.reserve(new OrderItem("A", 1.0, 0, "TOY")));
        assertEquals(1, m.available("A"));
    }

    @Test(expected = IllegalArgumentException.class)
    public void addRejectsNonPositive() {
        new InventoryManager().add("A", 0);
    }
}
