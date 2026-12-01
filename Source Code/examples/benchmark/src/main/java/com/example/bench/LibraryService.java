package com.example.bench;

import java.util.HashMap;
import java.util.Map;

public class LibraryService {
    private final Map<String, Integer> copies = new HashMap<>();

    public void addCopies(String isbn, int n) {
        copies.put(isbn, copies.getOrDefault(isbn, 0) + n);
    }

    public String borrow(String isbn, String memberType, int currentLoans) {
        if (copies.containsKey(isbn)) {
            if (copies.get(isbn) > 0) {
                int limit;
                if (memberType.equals("STUDENT")) {
                    limit = 3;
                } else if (memberType.equals("STAFF")) {
                    limit = 10;
                } else {
                    limit = 1;
                }
                if (currentLoans < limit) {
                    copies.put(isbn, copies.get(isbn) - 1);
                    return "OK";
                } else {
                    return "LIMIT_REACHED";
                }
            } else {
                return "NO_COPIES";
            }
        } else {
            return "UNKNOWN_BOOK";
        }
    }

    public double lateFee(int daysLate, String memberType) {
        if (daysLate <= 0) {
            return 0.0;
        }
        if (memberType.equals("STUDENT")) {
            double fee = daysLate * 0.25;
            if (fee > 10) {
                fee = 10;
            }
            return fee;
        } else if (memberType.equals("STAFF")) {
            return 0.0;
        } else {
            double fee = daysLate * 1.0;
            if (fee > 25) {
                fee = 25;
            }
            return fee;
        }
    }

    public int available(String isbn) {
        return copies.getOrDefault(isbn, 0);
    }
}
