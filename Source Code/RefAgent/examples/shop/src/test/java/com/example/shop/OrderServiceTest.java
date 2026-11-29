package com.example.shop;

import static org.junit.Assert.assertEquals;

import java.util.Arrays;
import java.util.Collections;
import org.junit.Test;

public class OrderServiceTest {
    private final OrderService service = new OrderService();

    @Test
    public void booksGetDiscountAndCanadianTax() {
        Customer c = new Customer("Ana", false, 0);
        double t = service.computeTotal(c, Arrays.asList(new OrderItem("B1", 20.0, 3, "BOOK")), "CA");
        assertEquals(59.85, t, 0.001);
    }

    @Test
    public void bulkFoodAndLoyalMember() {
        Customer c = new Customer("Bo", true, 6);
        double t = service.computeTotal(c, Arrays.asList(new OrderItem("F1", 10.0, 11, "FOOD")), "US");
        assertEquals(90.04, t, 0.001);
    }

    @Test
    public void smallOrderPaysShippingAbroad() {
        double t = service.computeTotal(null, Arrays.asList(new OrderItem("X", 10.0, 1, "TOY")), "FR");
        assertEquals(21.99, t, 0.001);
    }

    @Test
    public void emptyOrderIsZero() {
        assertEquals(0.0, service.computeTotal(new Customer("C", true, 1), Collections.emptyList(), "CA"), 0.001);
    }

    @Test
    public void newMemberGetsSmallDiscount() {
        Customer c = new Customer("D", true, 1);
        double t = service.computeTotal(c, Arrays.asList(new OrderItem("T", 100.0, 1, "TOY")), "CA");
        assertEquals(101.85, t, 0.001);
    }

    @Test
    public void invoiceLine() {
        assertEquals("A x2 @ 10.0 CAD = 18.0 CAD", service.formatInvoiceLine("A", 2, 10.0, 0.1, "CAD"));
    }
}
