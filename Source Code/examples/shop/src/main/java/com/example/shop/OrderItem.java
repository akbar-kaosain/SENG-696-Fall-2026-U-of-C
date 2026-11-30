package com.example.shop;

public class OrderItem {
    private final String sku;
    private final double unitPrice;
    private final int quantity;
    private final String category;

    public OrderItem(String sku, double unitPrice, int quantity, String category) {
        this.sku = sku;
        this.unitPrice = unitPrice;
        this.quantity = quantity;
        this.category = category;
    }

    public String getSku() { return sku; }
    public double getUnitPrice() { return unitPrice; }
    public int getQuantity() { return quantity; }
    public String getCategory() { return category; }
}
