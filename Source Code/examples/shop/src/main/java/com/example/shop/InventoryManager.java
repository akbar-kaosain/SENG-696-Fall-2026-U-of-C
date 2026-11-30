package com.example.shop;

import java.util.HashMap;
import java.util.Map;

public class InventoryManager {
    private final Map<String, Integer> stock = new HashMap<>();

    public void add(String sku, int qty) {
        if (qty <= 0) {
            throw new IllegalArgumentException("qty must be positive");
        }
        stock.put(sku, stock.getOrDefault(sku, 0) + qty);
    }

    public boolean reserve(OrderItem item) {
        Integer available = stock.get(item.getSku());
        if (available != null) {
            if (available >= item.getQuantity()) {
                if (item.getQuantity() > 0) {
                    stock.put(item.getSku(), available - item.getQuantity());
                    return true;
                } else {
                    return false;
                }
            } else {
                return false;
            }
        } else {
            return false;
        }
    }

    public int available(String sku) {
        return stock.getOrDefault(sku, 0);
    }
}
