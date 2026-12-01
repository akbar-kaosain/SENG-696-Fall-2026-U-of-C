package com.example.bench;

public class RiskAssessor {

    public String assess(Applicant a) {
        if (a.getCreditScore() < 300 || a.getCreditScore() > 850) {
            throw new IllegalArgumentException("invalid credit score");
        }
        int score = computeScore(a.getCreditScore(), a.getAnnualIncome(), a.getMonthlyDebt(),
                a.getYearsEmployed(), a.hasCollateral());
        if (score >= 70) {
            return "APPROVED";
        } else if (score >= 45) {
            return "REVIEW";
        } else {
            return "REJECTED";
        }
    }

    private int computeScore(int credit, double income, double monthlyDebt, int years, boolean collateral) {
        int score = 0;
        if (credit >= 750) {
            score += 40;
        } else if (credit >= 670) {
            score += 30;
        } else if (credit >= 580) {
            score += 15;
        }
        double ratio = income <= 0 ? 1.0 : (monthlyDebt * 12) / income;
        if (ratio < 0.2) {
            score += 30;
        } else if (ratio < 0.36) {
            score += 20;
        } else if (ratio < 0.5) {
            score += 5;
        }
        if (years >= 5) {
            score += 15;
        } else if (years >= 2) {
            score += 8;
        }
        if (collateral) {
            score += 10;
        }
        return score;
    }
}
