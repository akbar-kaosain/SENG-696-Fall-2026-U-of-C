package com.example.bench;

public class ShippingCostCalculator {

    public double cost(double weightKg, String zone, boolean express, double declaredValue) {
        if (weightKg <= 0) {
            throw new IllegalArgumentException("weight must be positive");
        }
        double total;
        if (zone.equals("LOCAL")) {
            total = 5.0;
        } else if (zone.equals("NATIONAL")) {
            total = 9.5;
        } else if (zone.equals("INTERNATIONAL")) {
            total = 24.0;
        } else {
            throw new IllegalArgumentException("unknown zone: " + zone);
        }
        if (weightKg <= 1) {
            total = total + 0;
        } else if (weightKg <= 5) {
            total = total + (weightKg - 1) * 1.5;
        } else if (weightKg <= 20) {
            total = total + 6 + (weightKg - 5) * 1.2;
        } else {
            total = total + 6 + 18 + (weightKg - 20) * 2.0;
        }
        if (express) {
            total = total * 1.75;
            if (zone.equals("INTERNATIONAL")) {
                total = total + 15;
            }
        }
        if (declaredValue > 100) {
            total = total + declaredValue * 0.02;
        }
        return Math.round(total * 100.0) / 100.0;
    }
}
