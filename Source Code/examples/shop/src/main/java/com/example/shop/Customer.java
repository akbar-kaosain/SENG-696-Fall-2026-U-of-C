package com.example.shop;

public class Customer {
    private final String name;
    private final boolean member;
    private final int loyaltyYears;

    public Customer(String name, boolean member, int loyaltyYears) {
        this.name = name;
        this.member = member;
        this.loyaltyYears = loyaltyYears;
    }

    public String getName() { return name; }
    public boolean isMember() { return member; }
    public int getLoyaltyYears() { return loyaltyYears; }
}
