package com.example.bench;

public class GradeCalculator {

    public String letterGrade(double score, boolean extraCredit, int lateDays) {
        double s = score;
        if (extraCredit) {
            s = s + 5;
        }
        if (lateDays > 0) {
            if (lateDays <= 3) {
                s = s - lateDays * 2;
            } else {
                s = s - 10;
            }
        }
        if (s > 100) {
            s = 100;
        }
        if (s < 0) {
            s = 0;
        }
        if (s >= 90) {
            return "A";
        } else if (s >= 80) {
            return "B";
        } else if (s >= 70) {
            return "C";
        } else if (s >= 60) {
            return "D";
        } else {
            return "F";
        }
    }

    public double gpa(String[] letters) {
        if (letters == null || letters.length == 0) {
            return 0.0;
        }
        double total = 0;
        for (String l : letters) {
            if (l.equals("A")) {
                total += 4.0;
            } else if (l.equals("B")) {
                total += 3.0;
            } else if (l.equals("C")) {
                total += 2.0;
            } else if (l.equals("D")) {
                total += 1.0;
            } else if (l.equals("F")) {
                total += 0.0;
            } else {
                throw new IllegalArgumentException("unknown grade: " + l);
            }
        }
        return Math.round(total / letters.length * 100.0) / 100.0;
    }
}
