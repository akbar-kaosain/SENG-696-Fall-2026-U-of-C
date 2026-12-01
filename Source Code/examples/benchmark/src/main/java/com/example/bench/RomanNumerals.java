package com.example.bench;

public class RomanNumerals {

    public String toRoman(int n) {
        if (n <= 0 || n >= 4000) {
            throw new IllegalArgumentException("out of range: " + n);
        }
        StringBuilder sb = new StringBuilder();
        while (n >= 1000) { sb.append("M"); n -= 1000; }
        if (n >= 900) { sb.append("CM"); n -= 900; }
        if (n >= 500) { sb.append("D"); n -= 500; }
        if (n >= 400) { sb.append("CD"); n -= 400; }
        while (n >= 100) { sb.append("C"); n -= 100; }
        if (n >= 90) { sb.append("XC"); n -= 90; }
        if (n >= 50) { sb.append("L"); n -= 50; }
        if (n >= 40) { sb.append("XL"); n -= 40; }
        while (n >= 10) { sb.append("X"); n -= 10; }
        if (n >= 9) { sb.append("IX"); n -= 9; }
        if (n >= 5) { sb.append("V"); n -= 5; }
        if (n >= 4) { sb.append("IV"); n -= 4; }
        while (n >= 1) { sb.append("I"); n -= 1; }
        return sb.toString();
    }

    public int fromRoman(String s) {
        if (s == null || s.isEmpty()) {
            throw new IllegalArgumentException("empty numeral");
        }
        int total = 0;
        for (int i = 0; i < s.length(); i++) {
            int v = value(s.charAt(i));
            if (i + 1 < s.length() && v < value(s.charAt(i + 1))) {
                total -= v;
            } else {
                total += v;
            }
        }
        return total;
    }

    private int value(char c) {
        switch (c) {
            case 'I': return 1;
            case 'V': return 5;
            case 'X': return 10;
            case 'L': return 50;
            case 'C': return 100;
            case 'D': return 500;
            case 'M': return 1000;
            default: throw new IllegalArgumentException("bad numeral: " + c);
        }
    }
}
