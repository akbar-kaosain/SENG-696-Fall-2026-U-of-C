package com.example.bench;

public class TemperatureConverter {

    public double convert(double value, String from, String to) {
        double result;
        if (from.equals(to)) {
            if (!from.equals("C") && !from.equals("F") && !from.equals("K")) {
                throw new IllegalArgumentException("unknown unit: " + from);
            }
            result = value;
        } else if (from.equals("C") && to.equals("F")) {
            result = value * 9 / 5 + 32;
        } else if (from.equals("C") && to.equals("K")) {
            result = value + 273.15;
        } else if (from.equals("F") && to.equals("C")) {
            result = (value - 32) * 5 / 9;
        } else if (from.equals("F") && to.equals("K")) {
            result = (value - 32) * 5 / 9 + 273.15;
        } else if (from.equals("K") && to.equals("C")) {
            result = value - 273.15;
        } else if (from.equals("K") && to.equals("F")) {
            result = (value - 273.15) * 9 / 5 + 32;
        } else {
            throw new IllegalArgumentException("unknown conversion: " + from + " -> " + to);
        }
        if (to.equals("K") && result < 0) {
            throw new IllegalArgumentException("below absolute zero");
        }
        return Math.round(result * 100.0) / 100.0;
    }
}
