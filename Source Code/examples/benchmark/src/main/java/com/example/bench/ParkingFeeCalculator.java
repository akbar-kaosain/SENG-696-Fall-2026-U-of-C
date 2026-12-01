package com.example.bench;

public class ParkingFeeCalculator {

    public double fee(int minutes, boolean weekend, boolean electric) {
        if (minutes < 0) {
            throw new IllegalArgumentException("minutes must not be negative");
        }
        int days = minutes / 1440;
        int rest = minutes % 1440;
        double total = 0;
        if (weekend) {
            total = days * 12.0;
        } else {
            total = days * 20.0;
        }
        if (rest > 15 || (days > 0 && rest > 0)) {
            int hours = (rest + 59) / 60;
            double part;
            if (weekend) {
                part = hours * 1.5;
                if (part > 12.0) {
                    part = 12.0;
                }
            } else {
                part = hours * 2.5;
                if (part > 20.0) {
                    part = 20.0;
                }
            }
            total = total + part;
        }
        if (electric) {
            total = total * 0.5;
        }
        return Math.round(total * 100.0) / 100.0;
    }
}
