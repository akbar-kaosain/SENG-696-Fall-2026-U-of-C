package com.example.bench;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

public class TextStatistics {

    public int wordCount(String text) {
        if (text == null) {
            return 0;
        }
        List<String> words = new ArrayList<>();
        for (String raw : text.split("\\s+")) {
            String w = raw.replaceAll("[^A-Za-z']", "").toLowerCase();
            if (!w.isEmpty()) {
                words.add(w);
            }
        }
        return words.size();
    }

    public int uniqueWordCount(String text) {
        if (text == null) {
            return 0;
        }
        Map<String, Integer> counts = new HashMap<>();
        for (String raw : text.split("\\s+")) {
            String w = raw.replaceAll("[^A-Za-z']", "").toLowerCase();
            if (!w.isEmpty()) {
                counts.put(w, counts.getOrDefault(w, 0) + 1);
            }
        }
        return counts.size();
    }

    public String mostFrequentWord(String text) {
        if (text == null) {
            return null;
        }
        Map<String, Integer> counts = new TreeMap<>();
        for (String raw : text.split("\\s+")) {
            String w = raw.replaceAll("[^A-Za-z']", "").toLowerCase();
            if (!w.isEmpty()) {
                counts.put(w, counts.getOrDefault(w, 0) + 1);
            }
        }
        String best = null;
        int bestCount = 0;
        for (Map.Entry<String, Integer> e : counts.entrySet()) {
            if (e.getValue() > bestCount) {
                best = e.getKey();
                bestCount = e.getValue();
            }
        }
        return best;
    }

    public double averageWordLength(String text) {
        if (text == null) {
            return 0.0;
        }
        int total = 0;
        int n = 0;
        for (String raw : text.split("\\s+")) {
            String w = raw.replaceAll("[^A-Za-z']", "").toLowerCase();
            if (!w.isEmpty()) {
                total += w.length();
                n++;
            }
        }
        if (n == 0) {
            return 0.0;
        }
        return Math.round((double) total / n * 100.0) / 100.0;
    }

    public int sentenceCount(String text) {
        if (text == null || text.trim().isEmpty()) {
            return 0;
        }
        int count = 0;
        boolean inEnd = false;
        for (int i = 0; i < text.length(); i++) {
            char c = text.charAt(i);
            if (c == '.' || c == '!' || c == '?') {
                if (!inEnd) {
                    count++;
                    inEnd = true;
                }
            } else {
                inEnd = false;
            }
        }
        char last = text.trim().charAt(text.trim().length() - 1);
        if (last != '.' && last != '!' && last != '?') {
            count++;
        }
        return count;
    }
}
