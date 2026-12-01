package com.example.bench;

public class Applicant {
    private final int creditScore;
    private final double annualIncome;
    private final double monthlyDebt;
    private final int yearsEmployed;
    private final boolean hasCollateral;

    public Applicant(int creditScore, double annualIncome, double monthlyDebt, int yearsEmployed,
                     boolean hasCollateral) {
        this.creditScore = creditScore;
        this.annualIncome = annualIncome;
        this.monthlyDebt = monthlyDebt;
        this.yearsEmployed = yearsEmployed;
        this.hasCollateral = hasCollateral;
    }

    public int getCreditScore() { return creditScore; }
    public double getAnnualIncome() { return annualIncome; }
    public double getMonthlyDebt() { return monthlyDebt; }
    public int getYearsEmployed() { return yearsEmployed; }
    public boolean hasCollateral() { return hasCollateral; }
}
