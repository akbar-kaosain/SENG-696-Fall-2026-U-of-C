package com.example.bench;

import java.util.ArrayList;
import java.util.List;

public class PasswordValidator {

    public List<String> validate(String pw) {
        List<String> problems = new ArrayList<>();
        if (pw == null) {
            problems.add("password is required");
            return problems;
        }
        if (pw.length() < 8) {
            problems.add("too short");
        }
        if (pw.length() > 64) {
            problems.add("too long");
        }
        boolean upper = false;
        for (int i = 0; i < pw.length(); i++) {
            if (Character.isUpperCase(pw.charAt(i))) {
                upper = true;
            }
        }
        if (!upper) {
            problems.add("needs an uppercase letter");
        }
        boolean lower = false;
        for (int i = 0; i < pw.length(); i++) {
            if (Character.isLowerCase(pw.charAt(i))) {
                lower = true;
            }
        }
        if (!lower) {
            problems.add("needs a lowercase letter");
        }
        boolean digit = false;
        for (int i = 0; i < pw.length(); i++) {
            if (Character.isDigit(pw.charAt(i))) {
                digit = true;
            }
        }
        if (!digit) {
            problems.add("needs a digit");
        }
        boolean special = false;
        for (int i = 0; i < pw.length(); i++) {
            if ("!@#$%^&*".indexOf(pw.charAt(i)) >= 0) {
                special = true;
            }
        }
        if (!special) {
            problems.add("needs a special character");
        }
        for (int i = 0; i < pw.length(); i++) {
            if (Character.isWhitespace(pw.charAt(i))) {
                problems.add("must not contain spaces");
                break;
            }
        }
        for (int i = 2; i < pw.length(); i++) {
            if (pw.charAt(i) == pw.charAt(i - 1) && pw.charAt(i) == pw.charAt(i - 2)) {
                problems.add("must not repeat a character 3 times");
                break;
            }
        }
        return problems;
    }

    public int strength(String pw) {
        if (pw == null || pw.isEmpty()) {
            return 0;
        }
        int score = 0;
        if (pw.length() >= 8) {
            score++;
        }
        if (pw.length() >= 12) {
            score++;
        }
        boolean hasUpper = false;
        boolean hasDigit = false;
        boolean hasSpecial = false;
        for (int i = 0; i < pw.length(); i++) {
            char c = pw.charAt(i);
            if (Character.isUpperCase(c)) {
                hasUpper = true;
            } else if (Character.isDigit(c)) {
                hasDigit = true;
            } else if ("!@#$%^&*".indexOf(c) >= 0) {
                hasSpecial = true;
            }
        }
        if (hasUpper && hasDigit) {
            score++;
        }
        if (hasSpecial) {
            score++;
        }
        return score;
    }
}
