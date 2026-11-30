package com.example.shop;

import java.util.List;

/**
 * Computes order totals. Deliberately written with code smells
 * (complex method, magic numbers, long parameter list) as a refactoring target.
 */
public class OrderService {

    private static final double BOOK_DISCOUNT = 0.95;
    private static final double BULK_FOOD_DISCOUNT = 0.9;
    private static final int BULK_FOOD_MIN_QUANTITY = 10;
    private static final double LONG_LOYALTY_DISCOUNT = 0.85;
    private static final double MID_LOYALTY_DISCOUNT = 0.9;
    private static final double NEW_MEMBER_DISCOUNT = 0.97;
    private static final int LONG_LOYALTY_YEARS = 5;
    private static final int MID_LOYALTY_YEARS = 2;
    private static final double TAX_CA = 1.05;
    private static final double TAX_US = 1.07;
    private static final double TAX_OTHER = 1.2;
    private static final double FREE_SHIPPING_THRESHOLD = 50;
    private static final double SHIPPING_FEE = 9.99;
    private static final double CENTS = 100.0;

    public double computeTotal(Customer customer, List<OrderItem> items, String country) {
        double total = 0;
        for (OrderItem item : items) {
            total += lineTotal(item);
        }
        total = applyLoyaltyDiscount(customer, total);
        total = applyTax(country, total);
        total = applyShippingFee(total);
        return roundToCents(total);
    }

    private double lineTotal(OrderItem item) {
        double line = item.getUnitPrice() * item.getQuantity();
        if (item.getCategory().equals("BOOK")) {
            return line * BOOK_DISCOUNT;
        }
        if (item.getCategory().equals("FOOD") && item.getQuantity() > BULK_FOOD_MIN_QUANTITY) {
            return line * BULK_FOOD_DISCOUNT;
        }
        return line;
    }

    private double applyLoyaltyDiscount(Customer customer, double total) {
        if (customer == null || !customer.isMember()) {
            return total;
        }
        if (customer.getLoyaltyYears() > LONG_LOYALTY_YEARS) {
            return total * LONG_LOYALTY_DISCOUNT;
        }
        if (customer.getLoyaltyYears() > MID_LOYALTY_YEARS) {
            return total * MID_LOYALTY_DISCOUNT;
        }
        return total * NEW_MEMBER_DISCOUNT;
    }

    private double applyTax(String country, double total) {
        if (country.equals("CA")) {
            return total * TAX_CA;
        }
        if (country.equals("US")) {
            return total * TAX_US;
        }
        return total * TAX_OTHER;
    }

    private double applyShipping(double total) {
        if (total < FREE_SHIPPING_THRESHOLD && total > 0) {
            return total + SHIPPING_FEE;
        }
        return total;
    }

    private double roundToCents(double amount) {
        return Math.round(amount * CENTS) / CENTS;
    }

    public String formatInvoiceLine(String sku, int quantity, double unitPrice, double discount, String currency) {
        double amount = quantity * unitPrice * (1 - discount);
        return sku + " x" + quantity + " @ " + unitPrice + " " + currency + " = "
                + roundToCents(amount) + " " + currency;
    }
}
