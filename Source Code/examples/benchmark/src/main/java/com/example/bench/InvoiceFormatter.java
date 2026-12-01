package com.example.bench;

import java.util.List;

public class InvoiceFormatter {

    public static class Line {
        final String name;
        final int quantity;
        final double unitPrice;

        public Line(String name, int quantity, double unitPrice) {
            this.name = name;
            this.quantity = quantity;
            this.unitPrice = unitPrice;
        }
    }

    public String format(String customer, List<Line> lines, String country) {
        StringBuilder sb = new StringBuilder();
        sb.append("INVOICE for ").append(customer).append("\n");
        sb.append("----------------------------------------\n");
        double subtotal = 0;
        for (Line l : lines) {
            double amount = l.quantity * l.unitPrice;
            subtotal += amount;
            sb.append(String.format("%-20s %3d x %8.2f = %9.2f", l.name, l.quantity, l.unitPrice, amount)).append("\n");
        }
        sb.append("----------------------------------------\n");
        sb.append(String.format("%-20s %25.2f", "Subtotal", subtotal)).append("\n");
        double discount = 0;
        if (subtotal > 1000) {
            discount = subtotal * 0.03;
            sb.append(String.format("%-20s %25.2f", "Discount (3%)", -discount)).append("\n");
        }
        double taxRate;
        if (country.equals("CA")) {
            taxRate = 0.05;
        } else if (country.equals("US")) {
            taxRate = 0.07;
        } else {
            taxRate = 0.0;
        }
        double tax = (subtotal - discount) * taxRate;
        if (tax > 0) {
            sb.append(String.format("%-20s %25.2f", "Tax", tax)).append("\n");
        }
        sb.append(String.format("%-20s %25.2f", "TOTAL", subtotal - discount + tax)).append("\n");
        return sb.toString();
    }
}
