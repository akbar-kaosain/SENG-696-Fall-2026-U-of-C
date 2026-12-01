package com.example.bench;

import static org.junit.Assert.*;

import org.junit.Test;

public class LibraryServiceTest {

    @Test
    public void borrowingRules() {
        LibraryService s = new LibraryService();
        s.addCopies("B1", 2);
        assertEquals("OK", s.borrow("B1", "STUDENT", 0));
        assertEquals(1, s.available("B1"));
        assertEquals("LIMIT_REACHED", s.borrow("B1", "STUDENT", 3));
        assertEquals("LIMIT_REACHED", s.borrow("B1", "GUEST", 1));
        assertEquals("OK", s.borrow("B1", "GUEST", 0));
        assertEquals("NO_COPIES", s.borrow("B1", "STAFF", 0));
        assertEquals("UNKNOWN_BOOK", s.borrow("ZZ", "STAFF", 0));
        assertEquals(0, s.available("B1"));
    }

    @Test
    public void staffHaveHighLimit() {
        LibraryService s = new LibraryService();
        s.addCopies("B2", 1);
        assertEquals("OK", s.borrow("B2", "STAFF", 9));
    }

    @Test
    public void lateFees() {
        LibraryService s = new LibraryService();
        assertEquals(0.0, s.lateFee(0, "STUDENT"), 1e-9);
        assertEquals(1.0, s.lateFee(4, "STUDENT"), 1e-9);
        assertEquals(10.0, s.lateFee(100, "STUDENT"), 1e-9);
        assertEquals(0.0, s.lateFee(30, "STAFF"), 1e-9);
        assertEquals(3.0, s.lateFee(3, "GUEST"), 1e-9);
        assertEquals(25.0, s.lateFee(40, "GUEST"), 1e-9);
        assertEquals(0.0, s.lateFee(-2, "GUEST"), 1e-9);
        assertEquals(2.0, s.lateFee(2, "VISITOR"), 1e-9);
    }
}
