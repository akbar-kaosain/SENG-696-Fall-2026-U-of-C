package com.example.shop;

import java.util.List;

/**
 * Computes order totals. Deliberately written with code smells
 * (complex method, magic numbers, long parameter list) as a refactoring target.
 */
public class OrderService {

    public double computeTotal(Customer customer, List<OrderItem> items, String country) {
        double total = 0;
        for (OrderItem item : items) {
            double line = item.getUnitPrice() * item.getQuantity();
            if (item.getCategory().equals("BOOK")) {
                line = line * 0.95;
            } else if (item.getCategory().equals("FOOD")) {
                if (item.getQuantity() > 10) {
                    line = line * 0.9;
                }
            }
            total += line;
        }
        if (customer != null && customer.isMember()) {
            if (customer.getLoyaltyYears() > 5) {
                total = total * 0.85;
            } else if (customer.getLoyaltyYears() > 2) {
                total = total * 0.9;
            } else {
                total = total * 0.97;
            }
        }
        if (country.equals("CA")) {
            total = total * 1.05;
        } else if (country.equals("US")) {
            total = total * 1.07;
        } else {
            total = total * 1.2;
        }
        if (total < 50 && total > 0) {
            total = total + 9.99;
        }
        return Math.round(total * 100.0) / 100.0;
    }

    public String formatInvoiceLine(String sku, int quantity, double unitPrice, double discount, String currency) {
        double amount = quantity * unitPrice * (1 - discount);
        return sku + " x" + quantity + " @ " + unitPrice + " " + currency + " = "
                + (Math.round(amount * 100.0) / 100.0) + " " + currency;
    }
}
