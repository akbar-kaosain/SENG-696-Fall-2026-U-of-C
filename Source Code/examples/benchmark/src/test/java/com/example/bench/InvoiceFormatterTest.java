package com.example.bench;

import static org.junit.Assert.*;

import com.example.bench.InvoiceFormatter.Line;
import java.util.Arrays;
import org.junit.Test;

public class InvoiceFormatterTest {
    private final InvoiceFormatter f = new InvoiceFormatter();

    @Test
    public void canadianTax() {
        String expected = "INVOICE for Ana\n----------------------------------------\n"
                + "Widget                 2 x    10.00 =     20.00\n"
                + "Gadget                 1 x     5.50 =      5.50\n"
                + "----------------------------------------\n"
                + "Subtotal                                 25.50\n"
                + "Tax                                       1.28\n"
                + "TOTAL                                    26.78\n";
        assertEquals(expected, f.format("Ana", Arrays.asList(new Line("Widget", 2, 10.0), new Line("Gadget", 1, 5.5)), "CA"));
    }

    @Test
    public void volumeDiscountAndUsTax() {
        String expected = "INVOICE for Bo Inc\n----------------------------------------\n"
                + "Laptop                 1 x  1200.00 =   1200.00\n"
                + "----------------------------------------\n"
                + "Subtotal                               1200.00\n"
                + "Discount (3%)                           -36.00\n"
                + "Tax                                      81.48\n"
                + "TOTAL                                  1245.48\n";
        assertEquals(expected, f.format("Bo Inc", Arrays.asList(new Line("Laptop", 1, 1200.0)), "US"));
    }

    @Test
    public void noTaxLineForOtherCountries() {
        String expected = "INVOICE for Cleo\n----------------------------------------\n"
                + "Pen                   10 x     1.25 =     12.50\n"
                + "----------------------------------------\n"
                + "Subtotal                                 12.50\n"
                + "TOTAL                                    12.50\n";
        assertEquals(expected, f.format("Cleo", Arrays.asList(new Line("Pen", 10, 1.25)), "DE"));
    }
}
